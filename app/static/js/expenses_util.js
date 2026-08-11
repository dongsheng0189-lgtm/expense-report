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

// 補「選中值不在清單裡」的 fallback option（舊單用的分類已被隱藏，或該分類被停用）：
// 否則瀏覽器會顯示第一個 option「未分類」，使用者看到錯的分類，而稽核端的打勾會把
// 當下 select 的值原封送回 → 原本的 category_id 被靜默寫成 null。分組/扁平兩種模式
// 都要有這個安全網，所以抽成共用函式。selectedName 通常帶 e.category_name（後端不分
// active/隱藏都解得出名稱）。
function fallbackOptionHtml(selectedId, selectedName) {
  if (selectedId === null || selectedId === undefined || selectedId === '') return '';
  const label = selectedName ? `${esc(selectedName)}（已停用）` : '（已停用分類）';
  return `<option value="${esc(selectedId)}" selected>${label}</option>`;
}

// 扁平清單 → <option> 字串。員工/主管用：選項太多時大類分組反而讓常用的難找，
// 這裡直接平鋪、首列固定「未分類」空值 option、selectedId 對應的 option 加 selected。
function categoryOptionsHtmlFlat(list, selectedId, selectedName) {
  let html = '<option value="">未分類</option>';
  let found = false;
  (list || []).forEach((c) => {
    const isSel = String(c.id) === String(selectedId);
    if (isSel) found = true;
    html += `<option value="${c.id}"${isSel ? ' selected' : ''}>${esc(c.name)}</option>`;
  });
  if (!found) html += fallbackOptionHtml(selectedId, selectedName);
  return html;
}

// 樹狀清單 → <option> 字串。會計專用：74 項要靠大類結構定位，用 optgroup 包住子項
// （2026-08-11 使用者真機測試裁決：分組跟「常用排最前面」互斥，會計端放棄常用前置）。
// 無子項的大類（如「特支」）自成一個 optgroup、底下放一個同名可選 option（值＝大類
// 自己的 id）——原生 <select> 不會呈現單一 <option> 的粗體，只能靠 optgroup 讓大類
// 名稱與其他大類看起來一致。
function categoryOptionsHtmlTree(tree, selectedId, selectedName) {
  let html = '<option value="">未分類</option>';
  let found = false;
  (tree || []).forEach((grp) => {
    const items = grp.items || [];
    if (items.length === 0) {
      const isSel = String(grp.id) === String(selectedId);
      if (isSel) found = true;
      html += `<optgroup label="${esc(grp.name)}"><option value="${grp.id}"${isSel ? ' selected' : ''}>${esc(grp.name)}</option></optgroup>`;
      return;
    }
    html += `<optgroup label="${esc(grp.name)}">`;
    items.forEach((it) => {
      const isSel = String(it.id) === String(selectedId);
      if (isSel) found = true;
      html += `<option value="${it.id}"${isSel ? ' selected' : ''}>${esc(it.name)}</option>`;
    });
    html += '</optgroup>';
  });
  if (!found) html += fallbackOptionHtml(selectedId, selectedName);
  return html;
}

// 把分類清單（樹狀或扁平皆可）攤平成 [{id, name}] 可選項清單。給只需要清單本身、不需要
// 渲染 <option> 的呼叫點用（例如 reconcile.js 的分類篩選下拉，要拿 id 去跟
// expense.category_id 比對）。樹狀時：有子項的大類只是容器不可選，取其 items；
// 無子項的大類（如「特支」）本身就是可選項，跟 categoryOptionsHtml 的判斷邏輯一致。
export function flattenCategoryList(list) {
  const isTree = Array.isArray(list) && list.length > 0 && Array.isArray(list[0].items);
  if (!isTree) return list || [];
  const out = [];
  list.forEach((g) => {
    if (g.items && g.items.length) out.push(...g.items);
    else out.push({ id: g.id, name: g.name });
  });
  return out;
}

// 分類清單 → <option> 字串（純函式，不依賴 DOM）。依資料形狀判斷怎麼渲染：後端
// /expenses/categories 對會計回樹狀 [{id, name, items:[…]}]、對員工/主管回扁平
// [{id, name}]（見 app/expenses/routes.py:categories）。呼叫點不用分角色判斷。
export function categoryOptionsHtml(list, selectedId, selectedName) {
  const isTree = Array.isArray(list) && list.length > 0 && Array.isArray(list[0].items);
  return isTree
    ? categoryOptionsHtmlTree(list, selectedId, selectedName)
    : categoryOptionsHtmlFlat(list, selectedId, selectedName);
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
