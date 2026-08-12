/**
 * Service Worker — PWA 離線殼
 *   - /static/manifest.json、/static/icons/*：cache-first + 背景更新（非程式碼，見下）
 *   - 其餘 /static/*（js/css）：network-first（線上永遠拿最新，離線退回快取讓計算機幌子可用）
 *   - /auth/*、/face/*、/api/*：network-first 且「絕不快取」（認證/影像/匯率）
 *   - 導覽：network-first，離線 fallback 到快取
 * 所有分支保證回傳 Response（避免 respondWith(undefined) 例外）。
 */
// CACHE_NAME 現在只用於「離線快取的版本命名」；因 js/css 仍是 network-first，
// 前端改動線上會即時生效、不再需要為了讓改動生效而 bump（bump 只影響離線快取汰換）。
const CACHE_NAME = 'calc-v152';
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

// 導覽專用 network-first：優先用 Navigation Preload 已經在跑的那個請求（與 SW 開機並行），
// 沒有預載（首次啟用、瀏覽器不支援）才自己發。離線時退回快取的殼，計算機幌子仍可用。
async function navigationFirst(event) {
  try {
    const preloaded = await event.preloadResponse;
    if (preloaded) return preloaded;
    return await fetch(event.request);
  } catch (err) {
    const cached = await caches.match(event.request);
    return cached || Response.error();
  }
}

async function networkFirst(request) {
  try {
    return await fetch(request);
  } catch (err) {
    const cached = await caches.match(request);
    return cached || Response.error();
  }
}

// 靜態資產 network-first：線上永遠拿最新並回寫快取；離線/失敗才退回快取。
async function staticNetworkFirst(request) {
  const cache = await caches.open(CACHE_NAME);
  try {
    // cache:'reload' → 直接向伺服器抓、繞過瀏覽器 HTTP 快取（否則 4hr HTTP 快取會回舊 JS）。
    const resp = await fetch(request, { cache: 'reload' });
    if (resp && resp.ok) {
      cache.put(request, resp.clone());
      return resp;
    }
    const cached = await cache.match(request);
    return cached || resp;   // 非 ok（暫時 5xx 等）→ 有快取先兜底
  } catch (err) {
    const cached = await cache.match(request);
    return cached || Response.error();
  }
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

  // 認證/影像/匯率：network-first，絕不快取
  if (url.pathname.startsWith('/auth/') ||
      url.pathname.startsWith('/face/') ||
      url.pathname.startsWith('/api/') ||
      url.pathname === '/expenses' ||
      url.pathname.startsWith('/expenses/')) {
    event.respondWith(networkFirst(event.request));
    return;
  }

  // 靜態(js/css)：network-first（根治「吃舊快取」——線上一律先拿最新，順手更新快取；
  // 抓不到才退回快取，讓計算機離線幌子仍可用）。這樣改前端不必再 bump/手動清快取。
  if (url.pathname.startsWith('/static/')) {
    event.respondWith(staticNetworkFirst(event.request));
    return;
  }

  // 導覽（含 '/'）：network-first + Navigation Preload
  if (event.request.mode === 'navigate') {
    event.respondWith(navigationFirst(event));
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
