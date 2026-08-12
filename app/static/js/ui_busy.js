// 送出中狀態 + 防連點（全 App 共用）。
//
// 為什麼需要：門市在 4G 下一次往返 400ms 起跳（實測登入的 /auth/verify 就 1199ms），
// 而原本這些送出/丟棄按鈕按下去完全沒有視覺變化 —— 使用者以為沒按到就再按一次，
// POST 建帳會真的多建一筆，DELETE 則是第二個請求拿到 404、畫面卻顯示「丟棄失敗」
// （2026-08-12 真機驗收踩到，員工無單據建帳一次建出四筆一樣的單）。
//
// 用法：把整個 handler 內容包進來，錯誤處理仍留在 handler 自己（各處訊息不同）。
//   btn.addEventListener('click', () => withBusy(btn, async () => { ... }, '送出中…'));
//
// btn 只需要有 disabled / textContent 兩個屬性（測試用假物件即可）。
export function withBusy(btn, fn, busyText) {
  if (btn.disabled) return Promise.resolve();   // 進行中：直接忽略這次點擊
  const orig = btn.textContent;
  btn.disabled = true;
  if (busyText) btn.textContent = busyText;
  return Promise.resolve().then(fn).finally(() => {
    btn.disabled = false;
    btn.textContent = orig;
  });
}
