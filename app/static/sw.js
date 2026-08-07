/**
 * Service Worker — PWA 離線殼
 *   - /static/*：network-first（線上永遠拿最新，離線退回快取讓計算機幌子可用）
 *   - /auth/*、/face/*、/api/*：network-first 且「絕不快取」（認證/影像/匯率）
 *   - 導覽：network-first，離線 fallback 到快取
 * 所有分支保證回傳 Response（避免 respondWith(undefined) 例外）。
 */
// CACHE_NAME 現在只用於「離線快取的版本命名」；因 /static/ 已改 network-first，
// 前端改動線上會即時生效、不再需要為了讓改動生效而 bump（bump 只影響離線快取汰換）。
const CACHE_NAME = 'calc-v139';
const STATIC_URLS = [
  '/',
  '/static/css/app.css',
  '/static/js/main.js',
  '/static/js/calculator.js',
  '/static/js/currency.js',
  '/static/js/secret.js',
  '/static/js/fx.js',
  '/static/js/camera.js',
  '/static/js/face_capture_modal.js',
  '/static/js/auth.js',
  '/static/js/idle_screen.js',
  '/static/js/amount_mask.js',
  '/static/js/expenses_util.js',
  '/static/js/expenses_api.js',
  '/static/js/admin_util.js',
  '/static/js/audit_util.js',
  '/static/js/capture.js',
  '/static/js/pending.js',
  '/static/js/employee_app.js',
  '/static/js/review.js',
  '/static/js/lightbox.js',
  '/static/js/wk_modal.js',
  '/static/js/mb_util.js',
  '/static/js/manager_app.js',
  '/static/js/super_app.js',
  '/static/js/manager_audit_mobile.js',
  '/static/js/admin_api.js',
  '/static/js/admin_audit.js',
  '/static/js/admin_accounts.js',
  '/static/js/admin_devices.js',
  '/static/js/admin_logs.js',
  '/static/js/paginate.js',
  '/static/js/periods_api.js',
  '/static/js/month_report.js',
  '/static/js/reports_api.js',
  '/static/js/super_stores_mobile.js',
  '/static/js/push_subscribe.js',
  '/static/manifest.json',
];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE_NAME).then((c) => c.addAll(STATIC_URLS)));
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
  );
  self.clients.claim();
});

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

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);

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

  // 導覽（含 '/'）：network-first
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
