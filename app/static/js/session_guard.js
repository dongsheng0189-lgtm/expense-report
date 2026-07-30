// session 失效（過期/未登入）→ 硬導回計算機（登入畫面 /）。
// 比照 reauth_lock.js / location_block.js 的 reportIfXxx 慣例，供各 fetch wrapper 呼叫。
// reauth_required（PIN 鎖）不在此處理——那不清 session、不該踢出。
let _kicked = false;

export function isSessionExpired(status, data) {
  return status === 401 && !!data &&
    (data.status === 'session_expired' || data.status === 'not_logged_in');
}

// 命中即把使用者導回計算機；_kicked 防同頁多發並行請求造成重複導向。
// 讀 globalThis.window：瀏覽器有、node 測試環境無（可注入 stub）。
export function reportIfSessionExpired(status, data) {
  if (_kicked) return;
  if (isSessionExpired(status, data)) {
    _kicked = true;
    const w = globalThis.window;
    if (w && w.location) w.location.href = '/';
  }
}

// 測試用：重置踢出旗標。
export function __resetForTests() { _kicked = false; }
