// session 失效（過期/未登入）→ 硬導回計算機（登入畫面 /）。
// 比照 reauth_lock.js / location_block.js 的 reportIfXxx 慣例，供各 fetch wrapper 呼叫。
// reauth_required（PIN 鎖）不在此處理——那不清 session、不該踢出。
let _kicked = false;

export function isSessionExpired(status, data) {
  if (status !== 401 || !data) return false;
  // 兩種未認證 401 形狀都要認：
  //  - gates.py 閒置逾時第一發：{status:'session_expired'}；auth 端點：{status:'not_logged_in'}
  //  - session 清空後之後每發走 @role_required（decorators.py）：{error:'unauthenticated'}
  //    （用 error 鍵、無 status）。少了這種，PWA 還原/切頁會卡「讀不到資料」而不被踢回計算機。
  // 仍排除 reauth_required（PIN 鎖：不清 session、不該踢出）——它 status 不在清單、也無此 error。
  return data.status === 'session_expired' || data.status === 'not_logged_in'
    || data.error === 'unauthenticated';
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
