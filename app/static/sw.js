/**
 * Service Worker — PWA 離線殼 + 開 App 不等網路
 *   - 導覽（'/'）、/static/css、/static/js/calc.js：**cache-first + 背景更新**
 *   - /static/js/report.js（報帳層）：**network-only，絕不快取**（一律最新）
 *   - /static/manifest.json、/static/icons/*：cache-first + 背景更新
 *   - /auth/*、/face/*、/api/*、/expenses/*：network-first 且絕不快取
 * 所有分支保證回傳 Response（避免 respondWith(undefined) 例外）。
 *
 * 為什麼幌子層要 cache-first（2026-08-12 實測）：手機從深度休眠醒來時，行動網路要重新
 * 連上基地台——真機量到一次 `ttfb=15118`（15 秒！）而伺服器端只花 23ms。只要開 App 這條
 * 路徑上還有任何一個必須等網路的東西，就會被放大成幾秒到十幾秒。唯一的解是不碰網路。
 *
 * 前提（已在 2026-08-12 完成）：`/` 這一頁已經不含任何 per-device 狀態（暗號雜湊等改由
 * GET /api/v1/fx 帶回），否則快取一份「當時尚未核准」的 HTML 會讓新核准的裝置打暗號沒反應。
 */
// CACHE_NAME 現在只用於「離線快取的版本命名」；因 js/css 仍是 network-first，
// 前端改動線上會即時生效、不再需要為了讓改動生效而 bump（bump 只影響離線快取汰換）。
const CACHE_NAME = 'calc-v153';
const STATIC_URLS = [
  '/',
  '/static/css/app.css',
  '/static/js/calc.js',
  '/static/manifest.json',
  '/static/icons/icon-192.png',
  '/static/icons/icon-180.png',
];

self.addEventListener('install', (event) => {
  // 逐一 add 而非 addAll：addAll 是全有全無，任一項 404 就整批 reject、SW 完全裝不起來。
  // 本機開發沒有打包產物 calc.js，用 addAll 會直接讓 SW 壞掉；順帶修掉原本
  // 「37 項裡刪掉任何一支 JS 就靜默裝不起來」的脆弱點。離線快取少一項不影響安裝。
  // 失敗要留痕：安裝照樣成功，但少了哪一項只有這行看得到，否則得手動翻 Cache Storage。
  event.waitUntil(caches.open(CACHE_NAME).then((c) =>
    Promise.all(STATIC_URLS.map((u) => c.add(u).catch(() => {
      console.warn('[sw] 預快取失敗（不影響安裝）:', u);
    })))
  ));
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    // Navigation Preload：App 被滑掉後 SW 也會被系統終止，下次開 App 的導覽請求原本要
    // 「先等 SW 開機、再由 fetch handler 發出」＝兩段串起來等。開了之後瀏覽器會在啟動
    // SW 的**同時**就把導覽請求送出去，兩件事並行，省掉等 SW 開機那段。
    if (self.registration.navigationPreload) {
      try { await self.registration.navigationPreload.enable(); } catch (e) { /* 不支援就算了 */ }
    }
    const keys = await caches.keys();
    await Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)));
  })());
  self.clients.claim();
});

// 導覽：cache-first + 背景更新。命中快取就直接回（開 App 零網路），背景用 Navigation
// Preload 已經在跑的那個請求（或自己 fetch）更新快取，下次開就是新版。
// ⚠️ 就算用了快取也要把 preloadResponse 消化掉，否則瀏覽器會警告預載回應沒人用。
async function cachedNavigation(event) {
  const cache = await caches.open(CACHE_NAME);
  const cached = await cache.match(event.request);
  const update = (async () => {
    try {
      const resp = (await event.preloadResponse) || await fetch(event.request);
      if (resp && resp.ok) cache.put(event.request, resp.clone());
      return resp;
    } catch (err) { return null; }
  })();
  if (cached) return cached;
  return (await update) || (await cache.match('/')) || Response.error();
}

async function networkFirst(request) {
  try {
    return await fetch(request);
  } catch (err) {
    const cached = await caches.match(request);
    return cached || Response.error();
  }
}

// 幌子層（CSS / shell JS）：先用快取回應（開 App 零網路），同時在背景抓新的存起來，
// 下次開就是新版。新 SW 接管時 base.html 的 controllerchange 會重載一次，落差就收斂了。
// cache:'reload' → 背景那一抓繞過瀏覽器 HTTP 快取，否則 4hr HTTP 快取會讓新版永遠進不來。
async function staleWhileRevalidate(request) {
  const cache = await caches.open(CACHE_NAME);
  const cached = await cache.match(request);
  const fetching = fetch(request, { cache: 'reload' })
    .then((resp) => { if (resp && resp.ok) cache.put(request, resp.clone()); return resp; })
    .catch(() => null);
  if (cached) return cached;          // 命中快取：不等網路
  const fresh = await fetching;
  return fresh || Response.error();   // 首次載入（快取還沒有）只能等網路
}

// 報帳層：一律最新、絕不快取。拿不到就讓 main.js 的 import() 失敗、顯示「無法連線」。
// 這條必須排在 /static/ 的快取分支之前，否則報帳程式碼會被快取住。
function isReportBundle(pathname) {
  return pathname === '/static/js/report.js' || pathname === '/static/js/report_entry.js';
}

// 非程式碼的靜態資產：PWA 安裝資訊與 icon。這類檔案**不可能造成「吃到舊程式碼」**
// ——那是 2026-08-04 把整個 /static/ 一刀切成 network-first 的唯一理由——但它們卻要
// 為此在每次開 App 各付一次往返（實測 manifest 478ms、icon-192 603ms）。
// 這裡把它們獨立出來走 cache-first，js/css 完全不動、維持 network-first。
function isNonCodeAsset(pathname) {
  return pathname === '/static/manifest.json' || pathname.startsWith('/static/icons/');
}

// cache-first + 背景更新：這次直接用快取（省一次往返），同時在背景抓新的，下次開就是新的。
// 對 manifest/icon 而言「晚一次生效」無關痛癢，它們幾乎不變。
async function cacheFirst(request) {
  const cache = await caches.open(CACHE_NAME);
  const cached = await cache.match(request);
  if (cached) {
    fetch(request)
      .then((resp) => { if (resp && resp.ok) cache.put(request, resp.clone()); })
      .catch(() => {});   // 背景更新失敗無所謂，這次已經用快取回應了
    return cached;
  }
  try {
    const resp = await fetch(request);
    if (resp && resp.ok) cache.put(request, resp.clone());
    return resp;
  } catch (err) {
    return Response.error();   // 沒快取又抓不到（首次載入時離線）
  }
}

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);

  // 非程式碼靜態資產：cache-first（必須排在下面的 /static/ 判斷之前）
  if (isNonCodeAsset(url.pathname)) {
    event.respondWith(cacheFirst(event.request));
    return;
  }

  // 報帳層：network-only（必須排在 /static/ 之前）
  if (isReportBundle(url.pathname)) {
    event.respondWith(fetch(event.request));
    return;
  }

  // 認證/影像/匯率：network-first，絕不快取
  if (url.pathname.startsWith('/auth/') ||
      url.pathname.startsWith('/face/') ||
      url.pathname.startsWith('/api/') ||
      url.pathname === '/expenses' ||
      url.pathname.startsWith('/expenses/')) {
    event.respondWith(networkFirst(event.request));
    return;
  }

  // 靜態(js/css)：cache-first + 背景更新（開 App 不等網路）
  if (url.pathname.startsWith('/static/')) {
    event.respondWith(staleWhileRevalidate(event.request));
    return;
  }

  // 導覽（含 '/'）：cache-first + 背景更新
  if (event.request.mode === 'navigate') {
    event.respondWith(cachedNavigation(event));
    return;
  }
  event.respondWith(networkFirst(event.request));
});

self.addEventListener('push', (event) => {
  let payload = {};
  try { payload = event.data ? event.data.json() : {}; } catch (e) { payload = {}; }
  const title = payload.title || '資安警示';
  const options = {
    body: payload.body || '',
    data: { url: payload.url || '/' },
    tag: 'security-alert',
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || '/';
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((cs) => {
      for (const c of cs) {
        if ('focus' in c) { c.navigate?.(url); return c.focus(); }
      }
      return self.clients.openWindow(url);
    })
  );
});
