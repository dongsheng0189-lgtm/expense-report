// 金額顯示遮罩：畫面上一律顯示「真實金額 ÷ DIVISOR」，使用者輸入的數字 ×DIVISOR 還原成真值。
// 目的是偽裝一致性——整個 App 對外裝成計算機，畫面上不該出現看得懂的報帳金額。
//
// 核心不變量：JS 的 state 與所有 API 往來一律是「真值」；只有印到畫面的最後一刻 mask，
// 只有從輸入框讀出來的第一刻 unmask。後端／DB 完全不知道遮罩的存在，存的永遠是真值。
//
// 要整個關掉這個功能：把 DIVISOR 改成 1，全系統立即恢復顯示真值。
export const DIVISOR = 10;

// null / undefined / 空字串 / 非有限數一律視為「沒有金額」回 null，由呼叫端決定顯示什麼。
function toFiniteNumber(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

/** 真值 → 顯示值（數字）。formatMasked 的內部積木，也單獨匯出供測試與日後需要
 *  未格式化數值的呼叫端使用。刻意不四捨五入——捨入只發生在 formatMasked 那層。 */
export function maskAmount(real) {
  const n = toFiniteNumber(real);
  return n === null ? null : n / DIVISOR;
}

/** 顯示值 → 真值（數字）。從輸入框讀出來時用。
 *  round 到「分」是為了消除浮點雜訊（129.05 * 10 在 IEEE754 下是 1290.5000000000002）。 */
export function unmaskAmount(shown) {
  const n = toFiniteNumber(shown);
  return n === null ? null : Math.round(n * DIVISOR * 100) / 100;
}

/** 真值 → 畫面上的金額文字。千分位 + 固定一位小數（整數 ÷10 必定剛好一位小數）。
 *  唯讀顯示與輸入框填值都用這支，確保畫面上每一處金額外觀完全一致。
 *  回 { text, negative }，negative 供呼叫端套紅字 class。 */
export function formatMasked(real) {
  const m = maskAmount(real);
  if (m === null) return { text: '—', negative: false };
  // 先四捨五入到顯示精度，再由同一個值決定文字與正負——否則 -0.4 會顯示成
  // 「-0.0 且 negative=true」，JS 負零更會出現「文字帶負號但 negative=false」。
  // `|| 0` 把 -0 正規化成 +0。
  const rounded = Math.round(m * 10) / 10 || 0;
  return {
    text: rounded.toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 }),
    negative: rounded < 0,
  };
}
