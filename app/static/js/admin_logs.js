import { api } from './admin_api.js';
import { escapeHtml } from './admin_util.js';
import { formatDateTimeTW, action_label } from './audit_util.js';
import { paginate } from './paginate.js';

// 台灣今日（YYYY-MM-DD）
function todayTW() {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Taipei', year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(new Date());
  return parts; // en-CA 產出 2026-07-09 格式
}

export async function renderLogs(container, identity, storeId) {
  const isSuper = identity.role === 'super_admin';
  if (isSuper && !storeId) {
    container.innerHTML = '<div class="wk-empty">請先於上方選擇一家店</div>';
    return;
  }
  const sid = isSuper ? storeId : null;

  // 先以台灣今日探一次，取得近 7 天有記錄的日期清單（available_dates）與員工清單。
  const { data: boot } = await api.auditLogs(sid, todayTW(), null);
  const dates = boot.available_dates || [];
  if (!dates.length) {
    container.innerHTML = '<div class="wk-empty">近 7 天沒有操作記錄</div>';
    return;
  }
  const actors = boot.actors || [];

  container.innerHTML = `
    <div class="wk-toolbar-row">
      日期：<select class="wk-select" id="lg-date">${
        dates.map((d) => `<option value="${d}">${d}</option>`).join('')}</select>
      員工：<select class="wk-select" id="lg-actor"><option value="">全部</option>${
        actors.map((a) => `<option value="${a.id}">${escapeHtml(a.name)}</option>`).join('')
      }</select>
    </div>
    <div class="wk-card"><div class="table-wrap"><table class="wk-table"><thead><tr>
      <th>時間</th><th>員工</th><th>單號</th><th>摘要</th><th>動作</th>
    </tr></thead><tbody id="lg-body"></tbody></table></div></div>
    <div class="wk-toolbar-row" id="lg-pager" style="justify-content:center;gap:12px">
      <button class="wk-btn" id="lg-prev">上一頁</button>
      <span id="lg-pageinfo"></span>
      <button class="wk-btn" id="lg-next">下一頁</button>
    </div>`;

  const dsel = container.querySelector('#lg-date');
  const asel = container.querySelector('#lg-actor');
  const body = container.querySelector('#lg-body');
  const prevBtn = container.querySelector('#lg-prev');
  const nextBtn = container.querySelector('#lg-next');
  const pageInfo = container.querySelector('#lg-pageinfo');
  dsel.value = dates[0]; // 預設最新那天

  const fmtVal = (v) => (v === null || v === undefined || v === '') ? '（空）' : String(v);
  // 「修改」等動作的改動明細：金額/分類/備註 A→B，讓經理一眼看出改了什麼、好追查。
  function changesHtml(changes) {
    if (!changes || !changes.length) return '';
    const txt = changes
      .map((c) => `${escapeHtml(c.field)} ${escapeHtml(fmtVal(c.from))}→${escapeHtml(fmtVal(c.to))}`)
      .join('；');
    return `<div style="font-size:12px;color:var(--wk-muted);margin-top:2px">${txt}</div>`;
  }

  let allItems = [];
  let page = 1;

  function renderPage() {
    const view = paginate(allItems, page);
    page = view.page;
    body.innerHTML = view.items.length
      ? view.items.map((i) => `<tr>
          <td class="au-time" data-label="時間">${formatDateTimeTW(i.ts)}</td>
          <td data-label="員工">${escapeHtml(i.actor_name || '')}</td>
          <td data-label="單號">${escapeHtml(i.doc_no || `#${i.expense_id}`)}</td>
          <td data-label="摘要">${escapeHtml(i.summary || '')}</td>
          <td data-label="動作">${action_label(i.action)}${changesHtml(i.changes)}</td>
        </tr>`).join('')
      : '<tr><td colspan="5">當天沒有操作記錄</td></tr>';
    pageInfo.textContent = `第 ${view.page}/${view.totalPages} 頁`;
    prevBtn.disabled = view.page <= 1;
    nextBtn.disabled = view.page >= view.totalPages;
  }

  async function load() {
    body.innerHTML = '<tr><td colspan="5">載入中…</td></tr>';
    const actorId = asel.value ? Number(asel.value) : null;
    const { data } = await api.auditLogs(sid, dsel.value, actorId);
    allItems = data.items || [];
    page = 1; // 切日期／換員工回第 1 頁
    renderPage();
  }

  dsel.addEventListener('change', load);
  asel.addEventListener('change', load);
  prevBtn.addEventListener('click', () => { page -= 1; renderPage(); });
  nextBtn.addEventListener('click', () => { page += 1; renderPage(); });
  load();
}
