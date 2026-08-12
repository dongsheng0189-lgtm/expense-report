import { api } from './admin_api.js';
import { listCategories } from './expenses_api.js';
import { escapeHtml } from './admin_util.js';
import { categoryOptionsHtml, lightLabel, parseAmountInput } from './expenses_util.js';
import {
  formatMoney, formatDateTimeTW, renderTrailRows, status_label, auditErrMsg, showResubmitTag,
  todayTW, wireManualEntrySubmit,
} from './audit_util.js';
import { openImageLightbox } from './lightbox.js';
import { wkConfirm } from './wk_modal.js';

// storeId：super_admin 選定的店；manager 傳 null（後端用本店）
// stores：全店清單（{id, code, viewable, active}），供經理唯讀 render 的「選店/空狀態快速鍵」用。
export async function renderAudit(container, identity, storeId, stores) {
  const isSuper = identity.role === 'super_admin';
  if (isSuper) return renderAuditReadonly(container, storeId, stores);
  // 主管：沿用現行可操作流程（待稽核／總表兩個 sub-tab），外觀 wk 化、行為不變。
  const sid = undefined;
  container.innerHTML = `
    <div class="audit-sub">
      <button class="ap-tab active" id="au-tab-pending" type="button">待稽核</button>
      <button class="ap-tab" id="au-tab-summary" type="button">總表查詢</button>
    </div>
    <div id="au-body"></div>`;
  const body = container.querySelector('#au-body');
  const tabP = container.querySelector('#au-tab-pending');
  const tabS = container.querySelector('#au-tab-summary');
  const setActive = (el) => {
    [tabP, tabS].forEach((b) => b.classList.remove('active')); el.classList.add('active');
  };
  tabP.addEventListener('click', () => { setActive(tabP); renderPending(body, sid); });
  tabS.addEventListener('click', () => { setActive(tabS); renderSummary(body, sid); });
  setActive(tabP);
  renderPending(body, sid);
}

// ===== 經理（super_admin）唯讀 render =====
// 全部門市（storeId 為 null）→ 空狀態卡＋各可見店快速鍵；選定店 → 依班別分組唯讀表
// （縮圖／摘要／單號·建立者·時間、店別、分類、金額、燈號＋徽章）。無編輯/打勾/交班。
// 選店/返回全部門市透過全域 #ap-store（isSuper 才存在）dispatch change，讓 admin.js 更新 state 並重繪。
function pickStore(id) {
  const sel = document.getElementById('ap-store');
  if (!sel) return;
  sel.value = id == null ? '' : String(id);
  sel.dispatchEvent(new Event('change'));
}

async function renderAuditReadonly(container, storeId, stores) {
  const viewableStores = (stores || []).filter((s) => s.viewable !== false);
  const scopeLabel = storeId == null
    ? '全部門市'
    : escapeHtml((viewableStores.find((s) => s.id === storeId) || {}).code || '');
  const toolbar = `
    <div class="wk-toolbar"><div class="wk-toolbar-row">
      <span class="wk-toolbar-title">交接班稽核</span>
      <span class="wk-badge wk-badge-locked">唯讀</span>
      <span class="wk-filter-label">打勾稽核由各店主管於交接班執行，經理僅檢視結果</span>
      <span class="wk-spacer"></span>
      <span class="wk-badge wk-badge-scope">${scopeLabel}</span>
    </div></div>`;

  if (storeId == null) {
    const btns = viewableStores.map((s) =>
      `<button class="wk-btn wk-btn-secondary" data-pick="${s.id}" type="button">${escapeHtml(s.code)}</button>`).join('');
    container.innerHTML = `${toolbar}
      <div class="wk-page-body"><div class="wk-empty-tip">
        請先在左側「<b>門市範圍</b>」選擇一家店<br>
        <span style="font-size:12px;color:var(--wk-faint)">選店同時決定稽核與月報表看哪家</span>
        <div class="wk-empty-stores">${btns}</div>
      </div></div>`;
    container.querySelectorAll('[data-pick]').forEach((b) =>
      b.addEventListener('click', () => pickStore(Number(b.dataset.pick))));
    return;
  }

  container.innerHTML = `${toolbar}<div class="wk-page-body"><div class="wk-empty">載入中…</div></div>`;
  const storeCode = scopeLabel;
  const pageBody = container.querySelector('.wk-page-body');
  pageBody.innerHTML = `
    <div class="wk-audit-back-bar">
      <button class="wk-btn wk-btn-secondary" id="au-ro-back" type="button">‹ 返回全部門市</button>
      <span class="wk-filter-label">目前檢視　<span class="wk-store-tag">${escapeHtml(storeCode)}</span></span>
    </div>
    <div class="audit-sub">
      <button class="ap-tab active" id="au-ro-tab-pending" type="button">待稽核</button>
      <button class="ap-tab" id="au-ro-tab-summary" type="button">總表查詢</button>
    </div>
    <div id="au-ro-tabbody"></div>`;
  pageBody.querySelector('#au-ro-back').addEventListener('click', () => pickStore(null));
  // 經理稽核＝主管兩 tab 版面但唯讀、無交接班：待稽核(唯讀) + 總表查詢(唯讀)。
  const tbody = pageBody.querySelector('#au-ro-tabbody');
  const tabP = pageBody.querySelector('#au-ro-tab-pending');
  const tabS = pageBody.querySelector('#au-ro-tab-summary');
  const setActive = (el) => { [tabP, tabS].forEach((b) => b.classList.remove('active')); el.classList.add('active'); };
  tabP.addEventListener('click', () => { setActive(tabP); renderPending(tbody, storeId, { readOnly: true }); });
  tabS.addEventListener('click', () => { setActive(tabS); renderSummary(tbody, storeId); });
  setActive(tabP);
  renderPending(tbody, storeId, { readOnly: true });
}

function shiftLabel(sh) {
  if (sh.handover_id === null) return '當前未歸班';
  const kind = sh.type === 'day' ? '結班' : '交班';
  return `第 ${sh.seq} 班（${kind} ${formatDateTimeTW(sh.closed_at)}）`;
}

// 「改：誰（時間）」小標，只掛在實際被改的欄位（金額/分類）下方。
// 舊資料無 last_modified_fields → 退回掛在金額欄（沿用舊行為）。
function lastModTag(e, field) {
  if (!e.last_modified_at) return '';
  const fields = e.last_modified_fields ? e.last_modified_fields.split(',') : null;
  const show = fields ? fields.includes(field) : (field === 'amount');
  if (!show) return '';
  return `<div class="au-lastmod">改：${escapeHtml(e.last_modified_by_name || '')}（${formatDateTimeTW(e.last_modified_at)}）</div>`;
}

// 🔄 標記另起一行掛在狀態欄下方（不佔表格寬度，比照 lastModTag 的做法）。
function resubmitTag(e) {
  if (!showResubmitTag(e)) return '';
  return `<div class="resubmit-tag">🔄 已重新確認 ${escapeHtml(formatDateTimeTW(e.resubmitted_at))}</div>`;
}

function summaryRowHtml(e) {
  return `
    <tr data-eid="${e.id}">
      <td class="au-docno">${escapeHtml(e.doc_no || `#${e.id}`)}</td>
      <td class="au-time">${formatDateTimeTW(e.created_at)}</td>
      <td>${escapeHtml(e.created_by_name || '')}</td>
      <td>${e.thumb_url ? `<img src="${e.thumb_url}" width="40" class="au-thumb" data-zoom="${e.image_url || ''}">` : '—'}</td>
      <td>${escapeHtml(e.summary || '')}${e.is_no_receipt ? ' <span class="au-mod">無單據</span>' : ''}</td>
      <td>${escapeHtml(e.category_name || '')}${lastModTag(e, 'category')}</td>
      <td>${e.amount == null ? '' : formatMoney(e.amount)}${e.is_modified_by_manager ? ' <span class="au-mod">主管改</span>' : ''}${lastModTag(e, 'amount')}</td>
      <td>${e.note ? escapeHtml(e.note) : ''}</td>
      <td>${lightLabel(e.light)}</td>
      <td>${escapeHtml(status_label(e.status))}${resubmitTag(e)}</td>
      <td>${escapeHtml(e.audited_by_name || '—')}</td>
      <td>${e.has_audit_log ? `<button class="au-trail-btn" data-trail="${e.id}" type="button">歷程</button>` : ''}</td>
    </tr>`;
}

// 歷程展開：委派綁定 scope 內的 [data-trail] 按鈕，點擊在該列下方插入一列
// 顯示 誰・時間・動作（含員工確認區改的那筆 + 主管簽核那筆）。總表/待稽核共用。
function wireTrails(scope, colspan) {
  scope.querySelectorAll('[data-trail]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const tr = btn.closest('tr');
      let box = tr.nextElementSibling;
      if (box && box.classList.contains('au-trail-tr')) { box.remove(); return; }
      box = document.createElement('tr');
      box.className = 'au-trail-tr';
      box.innerHTML = `<td colspan="${colspan}">載入中…</td>`;
      tr.after(box);
      try {
        const { data } = await api.expenseLogs(btn.dataset.trail);
        box.innerHTML = `<td colspan="${colspan}">${renderTrailRows(data.logs)}</td>`;
      } catch {
        box.innerHTML = `<td colspan="${colspan}">歷程載入失敗</td>`;
      }
    });
  });
}

async function renderSummary(body, sid, dateStr) {
  body.innerHTML = '載入中…';
  // 預設今日（沿用後端算好的當前營業日；summary-dates[0]=今日）
  const { data: dd } = await api.auditSummaryDates(sid);
  const dates = (dd && dd.dates) || [];
  const today = dates[0] || '';
  const sel = dateStr || today;
  const { data } = sel ? await api.auditByDate(sid, sel) : { data: { shifts: [], total: 0, count: 0 } };
  const shifts = data.shifts || [];
  const shiftBlocks = shifts.map((sh) => `
    <div class="wk-card au-group">
      <div class="wk-card-head au-group-head">${shiftLabel(sh)}　小計 ${formatMoney(sh.subtotal)}（${sh.count} 筆）</div>
      <div class="table-wrap">
      <table class="wk-audit-table"><thead><tr>
        <th>單號</th><th>建立</th><th>建立者</th><th>圖</th><th>摘要</th><th>分類</th><th>金額</th><th>備註</th><th>燈</th><th>狀態</th><th>稽核者</th><th>歷程</th>
      </tr></thead><tbody>${sh.items.map(summaryRowHtml).join('')}</tbody></table>
      </div>
    </div>`).join('');
  body.innerHTML = `
    <div class="au-day-nav">日期：<input type="date" id="au-day-date" value="${sel}"${today ? ` max="${today}"` : ''}></div>
    <div class="au-daytotal">當日總額 <b>${formatMoney(data.total)}</b>（${data.count} 筆）</div>
    ${shiftBlocks || '<div class="wk-empty">當天沒有單據</div>'}`;
  const dinp = body.querySelector('#au-day-date');
  if (dinp) dinp.addEventListener('change', (ev) => {
    if (ev.target.value) renderSummary(body, sid, ev.target.value);
  });
  body.querySelectorAll('.au-thumb').forEach((img) =>
    img.addEventListener('click', () => openImageLightbox(img.dataset.zoom)));
  wireTrails(body, 12);
}

// 逾期橫幅：清單載入時同時打 /audit/overdue，count>0 就在清單上方插一條提醒。
// 失敗（網路/權限）就當沒有逾期，不擋主流程。
async function overdueBannerHtml(sid) {
  try {
    const { status, data } = await api.auditOverdue(sid);
    if (status === 200 && data && data.count > 0) {
      return `<div class="ap-overdue">有 ${data.count} 筆 `
        + `${escapeHtml(data.oldest_business_date || '')} 以前的單還沒打勾</div>`;
    }
  } catch { /* 逾期提醒非關鍵路徑，靜默略過 */ }
  return '';
}

async function renderPending(body, sid, { readOnly = false } = {}) {
  body.innerHTML = '載入中…';
  const [{ data }, banner] = await Promise.all([api.auditPending(sid), overdueBannerHtml(sid)]);
  // 分類下拉僅可編輯（主管）需要；經理唯讀顯示分類名、不抓清單。
  const cats = readOnly
    ? []
    : (((await listCategories().catch(() => ({ data: {} }))).data || {}).categories || []);
  const groups = (data && data.groups) || [];
  // 無單據建帳表單只給主管：經理（readOnly）沒有打勾鈕/交接班，讓他建單也沒地方確認，
  // 建了也是孤兒單，所以唯讀模式整段不渲染（見 task brief 裁決①）。
  const manualHtml = readOnly ? '' : manualEntryToggleHtml();
  if (!groups.length) {
    body.innerHTML = `${banner}${manualHtml}<div class="wk-empty">沒有待稽核單據</div>`;
  } else {
    body.innerHTML = banner + manualHtml + groups.map((g) => `
      <div class="wk-card au-group">
        <div class="wk-card-head au-group-head">${g.business_date}　日小計 ${formatMoney(g.subtotal)}</div>
        <div class="table-wrap">
        <table class="wk-audit-table"><thead><tr>
          <th>單號</th><th>圖</th><th>建立</th><th>建立者</th><th>摘要</th><th>分類</th><th>金額</th><th>備註</th><th>燈</th><th></th>
        </tr></thead><tbody>
        ${g.items.map((e) => rowHtml(e, cats, readOnly)).join('')}
        </tbody></table>
        </div>
      </div>`).join('');
    if (!readOnly) wireRows(body, sid);
    wireTrails(body, 10);
  }
  if (!readOnly) {
    wireManualEntry(body, sid, cats);
    // 交班/結班 action bar 僅主管可操作；經理唯讀不 append（無交班/結班/即時小計）。
    body.appendChild(actionBar(sid, body));
  }
}

// ===== 無單據建帳（主管，Task 6）=====
// 「新增單據」開合鈕 + 表單容器；比照 reconcile.js 既有的 rc-manual-open/rc-manual-box
// 開合模式（同一套「清單上方掛一顆新增鈕」UI 慣例），送出成功後整頁 renderPending 重載，
// 開合狀態自然收合，不用額外管理。
function manualEntryToggleHtml() {
  return `
    <div class="au-manual-bar">
      <button class="wk-btn wk-btn-sm wk-btn-secondary" id="au-manual-open" type="button">＋ 新增單據</button>
    </div>
    <div id="au-manual-box"></div>`;
}

function manualEntryFormHtml(cats) {
  const today = todayTW();
  return `
    <div class="ap-form au-manual-form">
      <label>帳務日<input type="date" id="au-m-date" value="${today}" max="${today}"></label>
      <label>金額<input inputmode="decimal" id="au-m-amount" placeholder="金額"></label>
      <input id="au-m-summary" placeholder="摘要（可留空）">
      <select id="au-m-cat">${categoryOptionsHtml(cats, null)}</select>
      <input id="au-m-reason" placeholder="原因（可留空）">
      <input id="au-m-note" placeholder="備註（可留空）" maxlength="200">
      <button class="wk-btn wk-btn-primary" id="au-m-submit" type="button">送出</button>
      <button class="wk-btn wk-btn-secondary" id="au-m-cancel" type="button">取消</button>
      <div class="pd-row-err" id="au-m-err"></div>
    </div>`;
}

function wireManualEntry(body, sid, cats) {
  const openBtn = body.querySelector('#au-manual-open');
  const box = body.querySelector('#au-manual-box');
  if (!openBtn || !box) return;
  openBtn.addEventListener('click', () => {
    if (box.dataset.open === '1') { box.innerHTML = ''; box.dataset.open = ''; return; }
    box.dataset.open = '1';
    box.innerHTML = manualEntryFormHtml(cats);
    // 取消/送出的控制流程與手機版逐字相同，共用 audit_util.js 的 wireManualEntrySubmit；
    // 這裡只傳「桌面版查到的欄位元素」跟「桌面版的重載方式」兩件因平台而異的東西。
    wireManualEntrySubmit({
      box,
      fields: {
        businessDate: box.querySelector('#au-m-date'),
        amount: box.querySelector('#au-m-amount'),
        summary: box.querySelector('#au-m-summary'),
        categoryId: box.querySelector('#au-m-cat'),
        reason: box.querySelector('#au-m-reason'),
        note: box.querySelector('#au-m-note'),
      },
      submitBtn: box.querySelector('#au-m-submit'),
      cancelBtn: box.querySelector('#au-m-cancel'),
      errEl: box.querySelector('#au-m-err'),
      api,
      onDone: () => renderPending(body, sid),
    });
  });
}

// 讀 auditSummary 的 open bucket（已打勾、尚未歸班）寫入 action bar 的即時小計，
// 不重繪整個待稽核列表 → 不會蓋掉其他列正在編輯中的金額/分類。
// 另外把 pending bucket（待打勾＝submitted+rejected，跟 /audit/pending 同一組條件）
// 顯示在旁邊，不動 open 小計本身的口徑（仍只算已打勾，才能跟結班/總表金額對得起來）。
async function refreshSubtotal(body, sid) {
  const el = body.querySelector('#au-subtotal');
  if (!el) return;
  const { data } = await api.auditSummary(sid);
  const open = (data && data.open) || { subtotal: 0, count: 0 };
  const pending = (data && data.pending) || { subtotal: 0, count: 0 };
  el.textContent = `當前班即時小計 ${formatMoney(open.subtotal)}（${open.count} 筆）`;
  const pel = body.querySelector('#au-subtotal-pending');
  if (pel) pel.textContent = `待打勾 ${formatMoney(pending.subtotal)}（${pending.count} 筆）`;
}

function actionBar(sid, body) {
  const bar = document.createElement('div');
  bar.className = 'au-actionbar';
  bar.innerHTML = `
    <button class="wk-btn wk-btn-primary" id="au-shift" type="button">交班</button>
    <button class="wk-btn wk-btn-primary" id="au-day" type="button">結班</button>
    <span class="au-subtotal" id="au-subtotal"></span>
    <span class="au-subtotal au-subtotal-pending" id="au-subtotal-pending"></span>
    <span class="pd-row-err" id="au-bar-err"></span>`;
  const barErr = bar.querySelector('#au-bar-err');
  const doClose = async (type) => {
    const ok = await wkConfirm(type === 'day'
      ? { title: '確定要結班？', desc: '將結束今日營業班次並歸班。' }
      : { title: '確定要交班？', desc: '將把本班未歸班的單據歸為此交班。' });
    if (!ok) return;
    barErr.textContent = '';
    const { status, data } = await api.auditHandover(type, sid);
    barErr.textContent = status === 200
      ? `已${type === 'day' ? '結班' : '交班'}（本班 ${data.count} 筆）` : '操作失敗，請重試';
    if (status === 200) refreshSubtotal(body, sid);
  };
  bar.querySelector('#au-shift').addEventListener('click', () => doClose('shift'));
  bar.querySelector('#au-day').addEventListener('click', () => doClose('day'));
  // action bar 一建立就顯示目前的即時小計（body 稍後由呼叫端 append，
  // fetch 屬非同步、resolve 時 bar 已在 DOM 內）
  refreshSubtotal(body, sid);
  return bar;
}

function rowHtml(e, cats, readOnly = false) {
  const thumb = e.thumb_url
    ? `<img src="${e.thumb_url}" loading="lazy" width="48" class="au-thumb" data-zoom="${e.image_url || ''}">`
    : '—';
  const summaryCell = readOnly
    ? escapeHtml(e.summary || '')
    : `<input value="${escapeHtml(e.summary || '')}" placeholder="摘要" data-f="summary" class="wk-input">`;
  const catCell = readOnly
    ? escapeHtml(e.category_name || '未分類')
    // 帶 category_name：舊單的分類若已從選單隱藏，補一個 selected option 保住原值，
    // 否則打勾會把 category_id 寫成 null（打勾是連 amount/note/summary 一起送回的）
    : `<select data-f="category">${categoryOptionsHtml(cats, e.category_id, e.category_name)}</select>${lastModTag(e, 'category')}`;
  const amtCell = readOnly
    ? (e.amount == null ? '' : formatMoney(e.amount))
    : `<input value="${e.amount ?? ''}" inputmode="decimal" data-f="amount" class="wk-input">`;
  const noteCell = readOnly
    ? escapeHtml(e.note || '')
    : `<input value="${escapeHtml(e.note || '')}" maxlength="200" placeholder="備註（可留空）" data-f="note" class="wk-input">`;
  const rejectHtml = e.is_rejected ? `<div class="ap-reject-reason">會計退回：${escapeHtml(e.reject_reason || '')}</div>` : '';
  const trailHtml = e.has_audit_log ? `<button class="au-trail-btn" data-trail="${e.id}" type="button">歷程</button>` : '';
  const actionCell = readOnly
    ? `${rejectHtml}${trailHtml}`
    : `${rejectHtml}<button class="wk-btn wk-btn-sm wk-btn-primary" data-act="check" type="button">打勾</button><button class="wk-btn wk-btn-sm wk-btn-danger-soft" data-act="void" type="button">刪除</button>${trailHtml}<div class="pd-row-err" data-f="err"></div>`;
  return `<tr data-id="${e.id}"${e.is_rejected ? ' class="ap-row-rejected"' : ''}>
    <td class="au-docno">${escapeHtml(e.doc_no || `#${e.id}`)}</td>
    <td>${thumb}</td>
    <td class="au-time">${formatDateTimeTW(e.created_at)}</td>
    <td>${escapeHtml(e.created_by_name || '')}</td>
    <td>${summaryCell}</td>
    <td>${catCell}</td>
    <td>${amtCell}</td>
    <td>${noteCell}</td>
    <td>${lightLabel(e.light)}</td>
    <td>${actionCell}</td>
  </tr>`;
}

function wireRows(body, sid) {
  body.querySelectorAll('tr[data-id]').forEach((tr) => {
    const id = Number(tr.dataset.id);
    const err = tr.querySelector('[data-f="err"]');
    const cat = tr.querySelector('[data-f="category"]');
    const note = tr.querySelector('[data-f="note"]');
    const summary = tr.querySelector('[data-f="summary"]');
    const thumbEl = tr.querySelector('.au-thumb');
    if (thumbEl) thumbEl.addEventListener('click', () => openImageLightbox(thumbEl.dataset.zoom));
    cat.addEventListener('change', async () => {
      err.textContent = '';
      const categoryId = cat.value === '' ? null : Number(cat.value);
      try {
        const { status, data } = await api.auditEdit(id, { category_id: categoryId }, sid);
        if (status !== 200) err.textContent = auditErrMsg(status, data, '分類儲存失敗');
      } catch { err.textContent = '分類儲存失敗'; }
    });
    note.addEventListener('change', async () => {
      err.textContent = '';
      try {
        const { status, data } = await api.auditEdit(id, { note: note.value }, sid);
        if (status !== 200) err.textContent = auditErrMsg(status, data, '備註儲存失敗');
      } catch { err.textContent = '備註儲存失敗'; }
    });
    summary.addEventListener('change', async () => {
      err.textContent = '';
      try {
        const { status, data } = await api.auditEdit(id, { summary: summary.value }, sid);
        if (status !== 200) err.textContent = auditErrMsg(status, data, '摘要儲存失敗');
      } catch { err.textContent = '摘要儲存失敗'; }
    });
    tr.querySelector('[data-act="check"]').addEventListener('click', async () => {
      err.textContent = '';
      const parsed = parseAmountInput(tr.querySelector('[data-f="amount"]').value);
      if (!parsed.valid) { err.textContent = '金額格式不正確'; return; }
      const categoryId = cat.value === '' ? null : Number(cat.value);
      try {
        const editRes = await api.auditEdit(
          id, { amount: parsed.value, category_id: categoryId, note: note.value, summary: summary.value }, sid,
        );
        if (editRes.status !== 200) {
          err.textContent = auditErrMsg(editRes.status, editRes.data, '金額/分類/備註/摘要儲存失敗');
          return;
        }
        const { status, data } = await api.auditCheck(id, sid);
        if (status === 200) {
          const trail = tr.nextElementSibling;
          if (trail && trail.classList.contains('au-trail-tr')) trail.remove();
          tr.remove();
          refreshSubtotal(body, sid);
        } else err.textContent = auditErrMsg(status, data, '打勾失敗');
      } catch { err.textContent = '打勾失敗'; }
    });
    tr.querySelector('[data-act="void"]')?.addEventListener('click', async () => {
      if (!confirm('確定刪除此單？此單將作廢、不列入報帳，但保留紀錄可查（操作記錄看得到誰刪的）。')) return;
      err.textContent = '';
      try {
        const { status } = await api.auditVoid(id, sid);
        if (status === 200) {
          const trail = tr.nextElementSibling;
          if (trail && trail.classList.contains('au-trail-tr')) trail.remove();
          tr.remove();
          refreshSubtotal(body, sid);
        } else err.textContent = '刪除失敗';
      } catch { err.textContent = '刪除失敗'; }
    });
  });
}
