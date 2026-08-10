export function formatAmount(n) {
  if (n === null || n === undefined || Number.isNaN(n)) return '—';
  return Number(n).toLocaleString('en-US');
}

export function lightLabel(light) {
  return { green: '🟢', yellow: '🟡', red: '🔴' }[light] || '⚪';
}

// 加總金額（複查區總額）。用「分」為單位加總避免浮點誤差；忽略非有限數的 amount。
export function sumAmounts(expenses) {
  const cents = (expenses || []).reduce((acc, e) => {
    const a = e && e.amount;
    return typeof a === 'number' && Number.isFinite(a) ? acc + Math.round(a * 100) : acc;
  }, 0);
  return cents / 100;
}

// 解析使用者輸入的金額字串（去千分位逗號/空白/前置 NT$、$）。
// 回傳 { value, valid }；空字串或無法解析成有限數 → { value: null, valid: false }。
export function parseAmountInput(raw) {
  const s = String(raw == null ? '' : raw)
    .trim()
    .replace(/^NT\$/i, '')
    .replace(/^\$/, '')
    .replace(/,/g, '')
    .replace(/\s/g, '');
  if (s === '') return { value: null, valid: false };
  const n = Number(s);
  if (!Number.isFinite(n)) return { value: null, valid: false };
  return { value: n, valid: true };
}

function esc(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
}

// 分類清單 → <option> 字串（純函式，不依賴 DOM）。
// 後端 /expenses/categories 回傳的已是扁平清單 [{id, name}]（已排序、已過濾隱藏與
// 會計專用項），這裡直接平鋪、不再分組——項目太多時大類分組反而讓常用的難找。
// 首列固定「未分類」空值 option；selectedId 對應的 option 加 selected。
// selectedId 不在 list 裡（舊單用的分類已被隱藏，或該分類被停用）時補一個 selected
// 的 option：否則瀏覽器會顯示第一個 option「未分類」，使用者看到錯的分類，而稽核端的
// 打勾會把當下 select 的值原封送回 → 原本的 category_id 被靜默寫成 null。
// selectedName 通常帶 e.category_name（後端不分 active/隱藏都解得出名稱）。
export function categoryOptionsHtml(list, selectedId, selectedName) {
  let html = '<option value="">未分類</option>';
  let found = false;
  (list || []).forEach((c) => {
    const isSel = String(c.id) === String(selectedId);
    if (isSel) found = true;
    html += `<option value="${c.id}"${isSel ? ' selected' : ''}>${esc(c.name)}</option>`;
  });
  if (!found && selectedId !== null && selectedId !== undefined && selectedId !== '') {
    const label = selectedName ? `${esc(selectedName)}（已停用）` : '（已停用分類）';
    html += `<option value="${esc(selectedId)}" selected>${label}</option>`;
  }
  return html;
}

export function businessDateDisplay(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Taipei', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(d);
  const get = (t) => parts.find((p) => p.type === t).value;
  return `${get('year')}-${get('month')}-${get('day')}`;
}
