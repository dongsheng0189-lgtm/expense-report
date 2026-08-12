// 開機耗時觀測（客戶端）。
//
// 為什麼需要：伺服器 access log 顯示 origin 每個請求只花 20~30ms，但使用者「按 icon 到
// 看見計算機」體感 5 秒 ⇒ 時間全在客戶端（等 Service Worker 開機、TLS、下載、JS 解析、
// 首次繪製）。這些只有瀏覽器的 Navigation Timing 量得到，log 的秒級解析度推論不出來。
//
// 用 sendBeacon 送：非阻塞、不占用畫面載入的連線，失敗也不影響任何功能。
// 診斷完把伺服器的 CLIENT_TIMING_ENABLED 設 false 就會停止寫 log。

// nav＝PerformanceNavigationTiming，paints＝getEntriesByType('paint')。
// 除了 sw 之外都是「從導覽起點算起的累計毫秒」，直接排成時間軸看。
export function buildBootTiming(nav, paints = []) {
  if (!nav) return null;
  // 0 代表「這件事沒發生」（例如沒有 SW 參與時 workerStart 就是 0），要回 null，
  // 不能回 0——那會被讀成「只花 0ms」，剛好是相反的結論。
  const at = (v) => (typeof v === 'number' && v > 0 ? Math.round(v) : null);
  const fcp = (paints || []).find((p) => p.name === 'first-contentful-paint');
  return {
    type: nav.type || null,
    sw: nav.workerStart > 0 ? Math.round(nav.workerStart - nav.fetchStart) : null,
    ttfb: at(nav.responseStart),
    html: at(nav.responseEnd),
    fcp: fcp ? Math.round(fcp.startTime) : null,
    dcl: at(nav.domContentLoadedEventEnd),
    load: at(nav.loadEventEnd),
  };
}

export function reportBootTiming(w = window) {
  try {
    const perf = w.performance;
    const payload = buildBootTiming(
      perf && perf.getEntriesByType('navigation')[0],
      perf ? perf.getEntriesByType('paint') : [],
    );
    if (!payload || !w.navigator || !w.navigator.sendBeacon) return false;
    return w.navigator.sendBeacon(
      '/api/v1/boot-timing',
      new Blob([JSON.stringify(payload)], { type: 'application/json' }),
    );
  } catch {
    return false;   // 觀測絕不能反過來弄壞 App
  }
}
