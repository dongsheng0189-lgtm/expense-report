// 裝置失效（被刪除/撤銷/店別停用）→ 硬導回計算機（/）。
// 後端 _device_gate（gates.py）對未授權裝置回 403 {status:'device_not_approved'}。
// 前端原本無人處理此形狀，故被刪裝置只拿到通用錯誤、不會被踢出；此模組補上。
// 比照 session_guard.js / reauth_lock.js / location_block.js 的 reportIfXxx 慣例，供各 fetch wrapper 呼叫。
// 反應式：不輪詢（守鐵律），只在任一請求收到此回應時反應——使用者一切頁/一動作即被踢出。
let _kicked = false;

export function isDeviceRevoked(status, data) {
  return status === 403 && !!data && data.status === 'device_not_approved';
}

// 命中即把使用者導回計算機；_kicked 防同頁多發並行請求造成重複導向。
// 讀 globalThis.window：瀏覽器有、node 測試環境無（可注入 stub）。
export function reportIfDeviceRevoked(status, data) {
  if (_kicked) return;
  if (isDeviceRevoked(status, data)) {
    _kicked = true;
    const w = globalThis.window;
    if (w && w.location) w.location.href = '/';
  }
}

// 測試用：重置踢出旗標。
export function __resetForTests() { _kicked = false; }
