// 地點閘友善擋畫面（Phase 2 P2-b）。
// 本專案沒有單一全域 fetch 攔截器——各模組各自有 req()/jsonFetch()/j()/postJSON() 小 wrapper
// （見 admin_api.js / expenses_api.js / mb_util.js），故在這些既有 wrapper 內逐一掛鉤呼叫本模組，
// 等效於「全域」處理：任一 API 回 { status: 'location_blocked' }（HTTP 403）時，
// 全螢幕顯示「目前無法使用」（不揭露原因）、登出、導回登入畫面。
// 沿用 auth.js 既有的 .modal-backdrop/.modal-box 樣式，不新造樣式系統。
let shown = false;

export function isLocationBlocked(status, data) {
  return status === 403 && !!data && data.status === 'location_blocked';
}

export function showLocationBlocked() {
  if (shown) return;
  shown = true;
  const root = document.getElementById('modal-root');
  if (root) {
    root.innerHTML = `
      <div class="modal-backdrop">
        <div class="modal-box">
          <h2>目前無法使用</h2>
        </div>
      </div>`;
  }
  fetch('/auth/logout', { method: 'POST' }).catch(() => {}).finally(() => {
    setTimeout(() => { shown = false; location.reload(); }, 1500);
  });
}

// 供各 api wrapper 呼叫：偵測到 location_blocked 就觸發擋畫面（副作用），不影響原本 {status,data} 回傳值。
export function reportIfLocationBlocked(status, data) {
  if (isLocationBlocked(status, data)) showLocationBlocked();
}
