// 手機端字級調整（預設／中／大）。設定跟裝置走，存 localStorage。
// 純邏輯（nextScale/scaleLabel）與副作用（applyScale/readScale/saveScale）分開，
// 前者可直接用 node --test 測，不需要 DOM。
// 實際縮放由 CSS 完成：<html data-fs> → --mb-fs → 每個 font-size 的 calc()。
// 之所以需要這個功能：base.html 的 viewport 設了 user-scalable=no（PWA 體驗需要），
// 使用者連手指雙指放大都做不到，這是唯一能放大的途徑。

export const SCALES = ['', 'md', 'lg'];

const LABELS = { '': '預設', md: '中', lg: '大' };
const KEY = 'mb_font_scale';

export function nextScale(cur) {
  const i = SCALES.indexOf(cur);
  if (i < 0) return '';                       // 未知值 → 回到預設，不讓使用者卡住
  return SCALES[(i + 1) % SCALES.length];
}

export function scaleLabel(s) {
  return LABELS[s] || LABELS[''];
}

export function applyScale(root, s) {
  if (!root) return;
  // 預設級別把屬性刪掉而不是設成空字串：CSS 選擇器是 html[data-fs="md"]，
  // 留一個空屬性雖然不會命中，但 DOM 上多一個沒意義的屬性容易誤導除錯。
  if (s) root.dataset.fs = s;
  else delete root.dataset.fs;
}

export function readScale() {
  try {
    const v = localStorage.getItem(KEY) || '';
    return SCALES.includes(v) ? v : '';
  } catch {
    return '';                                // 無痕模式／localStorage 被停用
  }
}

export function saveScale(s) {
  try {
    localStorage.setItem(KEY, s);
  } catch {
    /* 存不進去就只在本次瀏覽期間生效，不擋使用者操作 */
  }
}
