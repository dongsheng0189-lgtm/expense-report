// 主管稽核 pane（UI 重塑 2026-07）：待稽核卡片 + action bar 交班/結班/取消 + 即時小計。
// 沿用桌面 admin_audit.js 同一資料流（admin_api.js audit 端點）與 data-f/data-act 契約，
// 只把 <tr> 換成 .mb-au-card。總表查詢（Task 3）另補 renderSummary。
import { api } from './admin_api.js';
import { listCategories } from './expenses_api.js';
import { escapeHtml } from './admin_util.js';
import { categoryOptionsHtml, lightLabel, parseAmountInput } from './expenses_util.js';
import {
  formatMoney, formatDateTimeTW, status_label, renderTrailRows, auditErrMsg, showResubmitTag,
  todayTW, wireManualEntrySubmit,
} from './audit_util.js';
import { openImageLightbox } from './lightbox.js';
import { wkConfirm } from './wk_modal.js';

// onSubTab(name, summaryIsCurrent)：子分頁切換／總表日期變更時回呼，呼叫端用 shouldShowActionBar
// 決定 action bar 要不要顯示。總表查詢**看當前那一班時要留著**（打勾後會跳過來核對，看完在
// 這裡按交班/結班很順手），翻到過去的營業日才隱藏（2026-08-12 使用者兩次裁決後的結論）。
export async function renderAuditPane(container, { onSubtotalChange, sid = undefined, readOnly = false, onSubTab = null } = {}) {
  container.innerHTML = `
    <div class="mb-subtabs" role="tablist" aria-label="稽核子功能">
      <button class="mb-subtab active" data-sub="pending" type="button">待稽核</button>
      <button class="mb-subtab" data-sub="summary" type="button">總表查詢</button>
    </div>
    <div id="mb-au-body"></div>`;
  const body = container.querySelector('#mb-au-body');
  const subs = container.querySelectorAll('.mb-subtab');
  const setSub = (name) => {
    subs.forEach((b) => b.classList.toggle('active', b.dataset.sub === name));
    if (name === 'pending') {
      if (onSubTab) onSubTab('pending', false);
      renderPending(body, onSubtotalChange, sid, readOnly);
    } else {
      // 先當成「不是當前」隱藏，等 renderSummary 查到日期清單再回報（避免載入中先閃一下）
      if (onSubTab) onSubTab('summary', false);
      renderSummary(body, undefined, sid,
                    (isCurrent) => { if (onSubTab) onSubTab('summary', isCurrent); });
    }
  };
  subs.forEach((b) => b.addEventListener('click', () => setSub(b.dataset.sub)));
  setSub('pending');
}

// 總表查詢：依營業日 + 班別分組的唯讀卡片（沿用 admin_audit.js:renderSummary 同一資料流）。
function shiftLabel(sh) {
  if (sh.handover_id === null) return '當前未歸班';
  const kind = sh.type === 'day' ? '結班' : '交班';
  return `第 ${sh.seq} 班（${kind} ${formatDateTimeTW(sh.closed_at)}）`;
}
const CHIP = { reconciled: 'chip-ok', rejected: 'chip-bad', audited: 'chip-line', submitted: 'chip-warn' };
export function roCardHtml(e) {
  const thumb = e.thumb_url
    ? `<img src="${e.thumb_url}" loading="lazy" class="mb-au-thumb au-thumb" data-zoom="${e.image_url || ''}" alt="收據">`
    : '<span class="mb-au-thumb none">—</span>';
  const amt = Number(e.amount); const neg = Number.isFinite(amt) && amt < 0;
  return `<article class="mb-ro-card" data-id="${e.id}">
    <div class="mb-ro-top">${thumb}
      <div class="mb-ro-main">
        <div class="mb-ro-line1"><span class="mb-au-docno">${escapeHtml(e.doc_no || `#${e.id}`)}</span>
          <span class="mb-ro-amt num${neg ? ' neg' : ''}">${formatMoney(e.amount)}</span></div>
        <div class="mb-ro-sum">${escapeHtml(e.summary || '')}${e.is_no_receipt ? ' <span class="au-mod">無單據</span>' : ''}</div>
        <div class="mb-ro-tags"><span class="chip chip-line">${escapeHtml(e.category_name || '未分類')}</span>
          <span class="chip ${CHIP[e.status] || 'chip-line'}">${escapeHtml(status_label(e.status))}</span></div>
        ${e.note ? `<div class="mb-ro-note">備註：${escapeHtml(e.note)}</div>` : ''}
        ${showResubmitTag(e) ? `<div class="mb-ro-resubmit"><span class="resubmit-tag">🔄 已重新確認 ${escapeHtml(formatDateTimeTW(e.resubmitted_at))}</span></div>` : ''}
        <div class="mb-ro-audit">稽核：${escapeHtml(e.audited_by_name || '—')}</div>
        ${e.has_audit_log ? '<button class="mb-au-hist-toggle" data-act="hist" type="button">▶ 歷程</button><div class="mb-au-hist" hidden></div>' : ''}
      </div></div></article>`;
}
// 歷程展開/收合：待稽核卡片（cardHtml/wireCards）與總表查詢唯讀卡片（roCardHtml/renderSummary）
// 共用同一顆「▶ 歷程」按鈕與同一套載入行為，抽成一支避免兩邊各自維護、久了跑掉
// （原本只有 wireCards 有掛，roCardHtml 完全沒有歷程按鈕就是這次要修的 bug）。
function wireHistToggle(card, id) {
  const histBtn = card.querySelector('[data-act="hist"]');
  if (!histBtn) return;
  histBtn.addEventListener('click', async () => {
    const box = card.querySelector('.mb-au-hist');
    if (!box.hidden) { box.hidden = true; return; }
    box.hidden = false; box.textContent = '載入中…';
    try { const { data } = await api.expenseLogs(id);
      box.innerHTML = renderTrailRows(data.logs);
    } catch { box.textContent = '歷程載入失敗'; }
  });
}

// 「當前這一班」＝ business-days 清單（新到舊）的第一天。
// ⚠️ 不能拿系統日期比：總表的日期分組跟著結班走，最後一次結班在 12 號時，當前未結班那批
// 的標籤就是 12 號，即使今天已經 13 號。
export function isCurrentBusinessDay(sel, dates) {
  return !!sel && !!(dates && dates.length) && sel === dates[0];
}

// action bar（交班/結班 + 當前班即時小計）要不要顯示。
// 待稽核一律有；總表查詢只有在看「當前這一班」時才有——打勾後會跳到總表查詢核對，
// 看完在那裡按交班/結班很順手，但翻到過去的營業日還出現就會讓人以為是對那天操作。
export function shouldShowActionBar({ sub, summaryIsCurrent }) {
  return sub === 'pending' || (sub === 'summary' && !!summaryIsCurrent);
}

async function renderSummary(body, dateStr, sid, onCurrentChange = null) {
  body.innerHTML = '<div class="mb-empty-state" style="display:block">載入中…</div>';
  const { data: dd } = await api.auditSummaryDates(sid);
  const dates = (dd && dd.dates) || [];
  const today = dates[0] || '';
  const sel = dateStr || today;
  if (onCurrentChange) onCurrentChange(isCurrentBusinessDay(sel, dates));
  const { data } = sel ? await api.auditByDate(sid, sel) : { data: { shifts: [], total: 0, count: 0 } };
  const shifts = data.shifts || [];
  const blocks = shifts.map((sh) => `
    <div class="mb-shift-head"><span class="s">${escapeHtml(shiftLabel(sh))}</span>
      <span class="sum">小計 <b class="num">${formatMoney(sh.subtotal)}</b>（${sh.count} 筆）</span></div>
    <div class="mb-cardlist">${sh.items.map(roCardHtml).join('')}</div>`).join('');
  body.innerHTML = `
    <div class="mb-au-daynav">營業日 <input type="date" id="mb-au-date" value="${sel}"${today ? ` max="${today}"` : ''}></div>
    <div class="mb-day-total"><span class="l">當日總額</span><span class="v num">${formatMoney(data.total)}（${data.count} 筆）</span></div>
    ${blocks || '<div class="mb-empty-state" style="display:block">當天沒有單據</div>'}`;
  const dinp = body.querySelector('#mb-au-date');
  if (dinp) dinp.addEventListener('change', (ev) => {
    if (ev.target.value) renderSummary(body, ev.target.value, sid, onCurrentChange);
  });
  body.querySelectorAll('.au-thumb').forEach((img) => img.addEventListener('click', () => openImageLightbox(img.dataset.zoom)));
  body.querySelectorAll('.mb-ro-card').forEach((card) => wireHistToggle(card, Number(card.dataset.id)));
}

async function overdueHtml(sid) {
  try {
    const { status, data } = await api.auditOverdue(sid);
    if (status === 200 && data && data.count > 0) {
      return `<div class="mb-overdue"><span>有 ${data.count} 筆 ${escapeHtml(data.oldest_business_date || '')} 以前的單還沒打勾，請優先處理。</span></div>`;
    }
  } catch { /* 逾期提醒非關鍵路徑，靜默略過 */ }
  return '';
}

async function renderPending(body, onSubtotalChange, sid, readOnly = false) {
  body.innerHTML = '<div class="mb-empty-state" style="display:block">載入中…</div>';
  const [{ data }, banner] = await Promise.all([api.auditPending(sid), overdueHtml(sid)]);
  const cats = readOnly ? [] : (((await listCategories().catch(() => ({ data: {} }))).data || {}).categories || []);
  const groups = (data && data.groups) || [];
  // 無單據建帳只給主管；經理（readOnly）沒有打勾/交接班，建了也是孤兒單，整段不渲染
  // （見 task brief 裁決①，與桌面 admin_audit.js 一致）。
  const manualHtml = readOnly ? '' : manualEntryToggleHtml();
  if (!groups.length) {
    body.innerHTML = banner + manualHtml + '<div class="mb-empty-state" style="display:block">沒有待稽核單據</div>';
    if (!readOnly) wireManualEntry(body, onSubtotalChange, sid, cats);
    if (onSubtotalChange) refreshSubtotal(onSubtotalChange, sid);
    return;
  }
  body.innerHTML = banner + manualHtml + groups.map((g) => `
    <div class="mb-day-head"><span class="d">${escapeHtml(g.business_date)}</span>
      <span class="sum">日小計 <b class="num">${formatMoney(g.subtotal)}</b></span></div>
    <div class="mb-cardlist">${g.items.map((e) => cardHtml(e, cats, readOnly)).join('')}</div>`).join('');
  wireCards(body, onSubtotalChange, sid, readOnly);
  if (!readOnly) wireManualEntry(body, onSubtotalChange, sid, cats);
  if (onSubtotalChange) refreshSubtotal(onSubtotalChange, sid);
}

// ===== 無單據建帳（主管，Task 6）=====
// 比照 pending.js 員工端「無單據建帳」卡片（mb-card/mb-manual-card/mb-field 家族，
// 已含 iOS 16px 防放大處理），開合鈕比照同檔 mb-toolbar 慣例。跟員工端的差異只有
// 多一個帳務日欄位（可選、預設台灣今天）與備註欄位，其餘欄位/驗證與桌面共用同一份
// buildManualEntryPayload。
function manualEntryToggleHtml() {
  return `
    <div class="mb-toolbar"><button class="mb-btn" id="mb-au-manual-open" type="button">＋ 新增單據</button></div>
    <div id="mb-au-manual-box"></div>`;
}

function manualEntryFormHtml(cats) {
  const today = todayTW();
  return `
    <div class="mb-card mb-manual-card">
      <h3>新增單據</h3>
      <div class="mb-field"><label>帳務日</label><input type="date" id="mb-m-date" value="${today}" max="${today}"></div>
      <div class="mb-field-row">
        <div class="mb-field"><label>分類</label><select id="mb-m-cat">${categoryOptionsHtml(cats, null)}</select></div>
        <div class="mb-field mb-f-amt"><label>金額</label><input inputmode="decimal" id="mb-m-amount" placeholder="金額"></div>
      </div>
      <div class="mb-field"><label>摘要</label><input id="mb-m-summary" placeholder="摘要（可留空）"></div>
      <div class="mb-field"><label>原因</label><input id="mb-m-reason" placeholder="原因（可留空）"></div>
      <div class="mb-field"><label>備註</label><input id="mb-m-note" placeholder="備註（可留空）" maxlength="200"></div>
      <div class="mb-card-actions">
        <button class="mb-btn mb-btn-primary" id="mb-m-submit" type="button">送出</button>
        <button class="mb-btn mb-btn-ghost" id="mb-m-cancel" type="button">取消</button>
      </div>
      <div class="pd-row-err" id="mb-m-err"></div>
    </div>`;
}

function wireManualEntry(body, onSubtotalChange, sid, cats) {
  const openBtn = body.querySelector('#mb-au-manual-open');
  const box = body.querySelector('#mb-au-manual-box');
  if (!openBtn || !box) return;
  openBtn.addEventListener('click', () => {
    if (box.dataset.open === '1') { box.innerHTML = ''; box.dataset.open = ''; return; }
    box.dataset.open = '1';
    box.innerHTML = manualEntryFormHtml(cats);
    // 取消/送出的控制流程與桌面版逐字相同，共用 audit_util.js 的 wireManualEntrySubmit；
    // 這裡只傳「手機版查到的欄位元素」跟「手機版的重載方式（多帶 onSubtotalChange/readOnly）」
    // 兩件因平台而異的東西。
    wireManualEntrySubmit({
      box,
      fields: {
        businessDate: box.querySelector('#mb-m-date'),
        amount: box.querySelector('#mb-m-amount'),
        summary: box.querySelector('#mb-m-summary'),
        categoryId: box.querySelector('#mb-m-cat'),
        reason: box.querySelector('#mb-m-reason'),
        note: box.querySelector('#mb-m-note'),
      },
      submitBtn: box.querySelector('#mb-m-submit'),
      cancelBtn: box.querySelector('#mb-m-cancel'),
      errEl: box.querySelector('#mb-m-err'),
      api,
      onDone: () => renderPending(body, onSubtotalChange, sid, false),
    });
  });
}

function cardHtml(e, cats, readOnly = false) {
  const thumb = e.thumb_url
    ? `<img src="${e.thumb_url}" loading="lazy" class="mb-au-thumb au-thumb" data-zoom="${e.image_url || ''}" alt="收據">`
    : '<span class="mb-au-thumb none">—</span>';
  const reject = e.is_rejected
    ? `<div class="mb-au-flag"><span>會計退回：${escapeHtml(e.reject_reason || '')}</span></div>` : '';
  const mgrEdit = e.is_modified_by_manager ? ' <span class="chip chip-warn">主管改</span>' : '';
  const noReceiptTag = e.is_no_receipt ? ' <span class="au-mod">無單據</span>' : '';
  // categoryOptionsHtml 第三參數帶 category_name：舊單的分類已被隱藏時補一個 selected option，
  // 否則打勾（連 amount/note/summary 一起送回）會把 category_id 清成 null。
  // 註解一定要留在 template literal 外——寫成 <!-- --> 會把這段內部邏輯說明渲染進客戶端 DOM，
  // 與本 App 對外偽裝成計算機的定位直接相衝。
  const fields = readOnly
    ? `<div class="mb-au-fields">
      <div class="mb-au-field full"><label>摘要</label><span class="mb-au-ro-val">${escapeHtml(e.summary || '')}${noReceiptTag}</span></div>
      <div class="mb-au-field"><label>分類</label><span class="mb-au-ro-val">${escapeHtml(e.category_name || '未分類')}</span></div>
      <div class="mb-au-field"><label>金額${mgrEdit}</label><span class="mb-au-ro-val num">${e.amount == null ? '' : formatMoney(e.amount)}</span></div>
      <div class="mb-au-field full"><label>備註</label><span class="mb-au-ro-val">${escapeHtml(e.note || '')}</span></div>
    </div>`
    : `<div class="mb-au-fields">
      <div class="mb-au-field full"><label>摘要${noReceiptTag}</label><input data-f="summary" placeholder="摘要" value="${escapeHtml(e.summary || '')}"></div>
      <div class="mb-au-field"><label>分類</label><select data-f="category">${categoryOptionsHtml(cats, e.category_id, e.category_name)}</select></div>
      <div class="mb-au-field"><label>金額${mgrEdit}</label><input class="amt num" inputmode="decimal" data-f="amount" value="${e.amount ?? ''}"></div>
      <div class="mb-au-field full"><label>備註</label><input data-f="note" maxlength="200" placeholder="備註（可留空）" value="${escapeHtml(e.note || '')}"></div>
    </div>`;
  const checkBtn = readOnly
    ? ''
    : '<div class="mb-au-btnrow"><button class="mb-au-check" data-act="check" type="button">✓ 打勾</button>'
      + '<button class="mb-au-void" data-act="void" type="button">刪除</button></div>'
      + '<div class="mb-au-err" data-f="err"></div>';
  return `<article class="mb-au-card" data-id="${e.id}">
    <div class="mb-au-top">
      ${thumb}
      <div class="mb-au-meta"><div class="mb-au-docno">${escapeHtml(e.doc_no || `#${e.id}`)}</div>
        <div class="mb-au-byline">${escapeHtml(e.created_by_name || '')} · ${formatDateTimeTW(e.created_at)}</div></div>
    </div>
    ${reject}
    ${fields}
    <div class="mb-au-light">${lightLabel(e.light)}</div>
    ${e.has_audit_log ? '<button class="mb-au-hist-toggle" data-act="hist" type="button">▶ 歷程</button><div class="mb-au-hist" hidden></div>' : ''}
    ${checkBtn}
  </article>`;
}

function wireCards(body, onSubtotalChange, sid, readOnly = false) {
  body.querySelectorAll('.mb-au-card').forEach((card) => {
    const id = Number(card.dataset.id);
    const thumbEl = card.querySelector('.au-thumb');
    if (thumbEl) thumbEl.addEventListener('click', () => openImageLightbox(thumbEl.dataset.zoom));
    wireHistToggle(card, id);
    if (readOnly) return;                          // 經理唯讀：只看縮圖/歷程，不掛編輯/打勾
    const err = card.querySelector('[data-f="err"]');
    const cat = card.querySelector('[data-f="category"]');
    const note = card.querySelector('[data-f="note"]');
    const summary = card.querySelector('[data-f="summary"]');
    cat.addEventListener('change', async () => {
      err.textContent = '';
      const categoryId = cat.value === '' ? null : Number(cat.value);
      try { const { status, data } = await api.auditEdit(id, { category_id: categoryId }, sid);
        if (status !== 200) err.textContent = auditErrMsg(status, data, '分類儲存失敗');
      } catch { err.textContent = '分類儲存失敗'; }
    });
    note.addEventListener('change', async () => {
      err.textContent = '';
      try { const { status, data } = await api.auditEdit(id, { note: note.value }, sid);
        if (status !== 200) err.textContent = auditErrMsg(status, data, '備註儲存失敗');
      } catch { err.textContent = '備註儲存失敗'; }
    });
    summary.addEventListener('change', async () => {
      err.textContent = '';
      try { const { status, data } = await api.auditEdit(id, { summary: summary.value }, sid);
        if (status !== 200) err.textContent = auditErrMsg(status, data, '摘要儲存失敗');
      } catch { err.textContent = '摘要儲存失敗'; }
    });
    card.querySelector('[data-act="check"]').addEventListener('click', async () => {
      err.textContent = '';
      const parsed = parseAmountInput(card.querySelector('[data-f="amount"]').value);
      if (!parsed.valid) { err.textContent = '金額格式不正確'; return; }
      const categoryId = cat.value === '' ? null : Number(cat.value);
      try {
        const editRes = await api.auditEdit(id, { amount: parsed.value, category_id: categoryId, note: note.value, summary: summary.value }, sid);
        if (editRes.status !== 200) {
          err.textContent = auditErrMsg(editRes.status, editRes.data, '金額/分類/備註/摘要儲存失敗');
          return;
        }
        const { status, data } = await api.auditCheck(id, sid);
        if (status === 200) { card.remove(); if (onSubtotalChange) refreshSubtotal(onSubtotalChange, sid); }
        else err.textContent = auditErrMsg(status, data, '打勾失敗');
      } catch { err.textContent = '打勾失敗'; }
    });
    card.querySelector('[data-act="void"]').addEventListener('click', async () => {
      if (!confirm('確定刪除此單？此單將作廢、不列入報帳，但保留紀錄可查（操作記錄看得到誰刪的）。')) return;
      err.textContent = '';
      try {
        const { status } = await api.auditVoid(id, sid);
        if (status === 200) { card.remove(); if (onSubtotalChange) refreshSubtotal(onSubtotalChange, sid); }
        else err.textContent = '刪除失敗';
      } catch { err.textContent = '刪除失敗'; }
    });
  });
}

async function refreshSubtotal(onSubtotalChange, sid) {
  try {
    const { data } = await api.auditSummary(sid);
    const open = (data && data.open) || { subtotal: 0, count: 0 };
    // pending 只有查當前班（不帶 before）才有值；action bar 一律看當前班，所以理論上
    // 恆有值，但仍防呆給預設 0，避免後端未來行為變動時前端整條式子炸掉。
    const pending = (data && data.pending) || { subtotal: 0, count: 0 };
    onSubtotalChange({ subtotalText: formatMoney(open.subtotal), count: open.count },
                      { subtotalText: formatMoney(pending.subtotal), count: pending.count });
  } catch { /* 小計非關鍵，失敗不擋 */ }
}

export function wireActionBar(barEl, { onSubtotalChange, sid = undefined } = {}) {
  const err = barEl.querySelector('#mb-ab-err');
  const doClose = async (type) => {
    const ok = await wkConfirm(type === 'day'
      ? { title: '確定要結班？', desc: '將結束今日營業班次並歸班。' }
      : { title: '確定要交班？', desc: '將把本班未歸班的單據歸為此交班。' });
    if (!ok) return;
    err.textContent = '';
    const { status, data } = await api.auditHandover(type, sid);
    err.textContent = status === 200 ? `已${type === 'day' ? '結班' : '交班'}（本班 ${data.count} 筆）` : '操作失敗，請重試';
    if (status === 200 && onSubtotalChange) refreshSubtotal(onSubtotalChange, sid);
  };
  barEl.querySelector('#mb-ab-shift').addEventListener('click', () => doClose('shift'));
  barEl.querySelector('#mb-ab-day').addEventListener('click', () => doClose('day'));
  if (onSubtotalChange) refreshSubtotal(onSubtotalChange, sid);
}
