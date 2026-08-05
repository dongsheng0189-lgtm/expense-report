// 經理手機殼（UI 重塑 2026-07）：抬頭（跨店選店）+ 可橫捲主分頁 + 7 pane。
// 取代經理在觸控裝置上原本走的桌面側邊欄工作台（admin.js showAdminPanel）；桌機仍走 admin.js。
// 混合：店別/月結殼/我的密碼原生；帳號/裝置/操作記錄重用經理電腦版 render 包 .mb-admin-embed；稽核用主管手機卡片版 renderAuditPane（唯讀）；
// 月報表交叉表重用 renderMonthReport（Task 2）。
import { escapeHtml, isValidPin } from './admin_util.js';
import { api } from './admin_api.js';
import { mbToast, stopPaneCamera, postJSON, wireFontScale } from './mb_util.js';
import { renderAuditPane } from './manager_audit_mobile.js';
import { renderAccounts } from './admin_accounts.js';
import { renderDevices } from './admin_devices.js';
import { renderLogs } from './admin_logs.js';
import { renderMonthReport } from './month_report.js';
import { periodsApi } from './periods_api.js';
import { renderStoresPane } from './super_stores_mobile.js';
import { renderSecurity } from './admin_security.js';

const root = () => document.getElementById('modal-root');
// 分頁順序對齊原型（稽核 首、月結 預設選中）
const TABS = ['audit', 'month', 'stores', 'accounts', 'devices', 'security', 'logs', 'mypw'];
const LABELS = {
  audit: '稽核', month: '月結', stores: '店別', accounts: '帳號', devices: '裝置',
  logs: '操作記錄', security: '資安', mypw: '我的密碼',
};

export function showSuperApp(identity) {
  const saved = Number(localStorage.getItem('admin_store_id'));
  const state = { tab: 'month', storeId: Number.isFinite(saved) && saved > 0 ? saved : null, stores: [] };

  const paneHtml = TABS.map((t) =>
    `<section class="mb-pane${t === state.tab ? ' active' : ''}" id="mb-pane-${t}" aria-label="${LABELS[t]}"></section>`).join('');
  // mypw 不放進底部分頁列（頂部 🔑 icon 已可改密碼）；仍保留 pane 供 icon 開啟。
  const tabBtns = TABS.filter((t) => t !== 'mypw').map((t) =>
    `<button class="mb-toptab${t === state.tab ? ' active' : ''}" data-tab="${t}" type="button">${LABELS[t]}${t === 'security' ? '<span class="mb-badge zero" id="mb-security-badge">0</span>' : ''}</button>`).join('');

  root().innerHTML = `
    <div class="mb-app" id="mb-app">
      <header class="mb-appbar">
        <div class="mb-who" id="mb-who">
          <span><span class="mb-name">${escapeHtml(identity.name)}</span><span class="mb-sub">經理・跨店</span></span>
        </div>
        <div class="mb-appbar-actions">
          <select class="mb-store-sel" id="ap-store" aria-label="選擇門市（同時決定稽核與月報表）"></select>
          <button class="mb-icon-btn mb-fs-btn" id="mb-fontsize" title="字級大小" aria-label="字級大小">字</button>
          <button class="mb-icon-btn" id="mb-mypw" title="我的密碼" aria-label="我的密碼">🔑</button>
          <button class="mb-icon-btn" id="mb-logout" title="登出" aria-label="登出">⎋</button>
        </div>
      </header>
      <nav class="mb-toptabs" role="tablist" aria-label="主功能">${tabBtns}</nav>
      <main class="mb-content">${paneHtml}</main>
      <div class="mb-toast" id="mb-toast" role="status" aria-live="polite"></div>
    </div>`;

  const panes = {};
  TABS.forEach((t) => { panes[t] = document.getElementById('mb-pane-' + t); });
  const storeSel = document.getElementById('ap-store');

  const reload = () => renderPane(state.tab);
  const refreshStores = async () => {
    try { const { data } = await api.getStores(); state.stores = (data && data.stores) || []; }
    catch { state.stores = []; }
    // 抬頭選店：全部門市 + 各可見店 code（保留當前選取）
    const opts = [`<option value=""${state.storeId == null ? ' selected' : ''}>全部門市</option>`]
      .concat(state.stores.filter((s) => s.viewable !== false).map((s) =>
        `<option value="${s.id}"${s.id === state.storeId ? ' selected' : ''}>${escapeHtml(s.code)}</option>`));
    storeSel.innerHTML = opts.join('');
  };
  const ctx = () => ({ identity, storeId: state.storeId, stores: state.stores, api, reload, refreshStores });

  function renderPane(name) {
    const el = panes[name];
    if (name === 'audit') {
      if (state.storeId == null) {
        el.innerHTML = '<div class="mb-empty-state" style="display:block">請先在上方選擇門市，再檢視稽核。</div>';
      } else {
        renderAuditPane(el, { sid: state.storeId, readOnly: true });   // 經理＝主管手機卡片版，唯讀、無交接班
      }
    } else if (name === 'month') {
      renderMonthPane(el);
    } else if (name === 'stores') {
      renderStoresPaneWrap(el);
    } else if (name === 'accounts') {
      el.innerHTML = '<div class="mb-pane-title" style="padding:12px 14px 0">帳號</div><div class="mb-admin-embed"></div>';
      renderAccounts(el.querySelector('.mb-admin-embed'), ctx());
    } else if (name === 'devices') {
      el.innerHTML = '<div class="mb-pane-title" style="padding:12px 14px 0">裝置</div><div class="mb-admin-embed"></div>';
      renderDevices(el.querySelector('.mb-admin-embed'), ctx());
    } else if (name === 'logs') {
      el.innerHTML = '<div class="mb-pane-title" style="padding:12px 14px 0">操作記錄</div><div class="mb-admin-embed"></div>';
      renderLogs(el.querySelector('.mb-admin-embed'), identity, state.storeId);
    } else if (name === 'security') {
      el.innerHTML = '<div class="mb-pane-title" style="padding:12px 14px 0">資安</div><div class="mb-admin-embed"></div>';
      renderSecurity(el.querySelector('.mb-admin-embed'), { onCountChange: setSecurityBadge });
    } else if (name === 'mypw') {
      renderMyPasswordPane(el);
    }
  }

  function showTab(name) {
    if (!panes[name] || name === state.tab) return;
    stopPaneCamera(panes[state.tab]);
    state.tab = name;
    document.querySelectorAll('.mb-toptab').forEach((t) => t.classList.toggle('active', t.dataset.tab === name));
    Object.entries(panes).forEach(([k, el]) => el.classList.toggle('active', k === name));
    document.querySelector('.mb-content').scrollTop = 0;
    renderPane(name);
  }

  document.querySelectorAll('.mb-toptab').forEach((t) => t.addEventListener('click', () => showTab(t.dataset.tab)));
  document.getElementById('mb-mypw').addEventListener('click', () => showTab('mypw'));
  wireFontScale();
  document.getElementById('mb-logout').addEventListener('click', async () => {
    stopPaneCamera(panes[state.tab]);
    await postJSON('/auth/logout');
    location.reload();
  });

  // 抬頭選店（跨店）：更新 storeId + localStorage，重繪當前 pane（稽核/月結吃它）。
  // 稽核/月結吃抬頭選店 state.storeId。
  storeSel.addEventListener('change', () => {
    state.storeId = storeSel.value ? parseInt(storeSel.value, 10) : null;
    if (state.storeId != null) localStorage.setItem('admin_store_id', String(state.storeId));
    else localStorage.removeItem('admin_store_id');
    renderPane(state.tab);
  });

  // 我的密碼 pane（自寫，沿用主管手機同流程：6 位數字 PIN，api.changeMyPassword）
  function renderMyPasswordPane(el) {
    el.innerHTML = `
      <div class="mb-ph-card"><h3>變更我的密碼</h3>
        <div class="mb-form-field"><label for="mb-pw-old">舊密碼</label><input type="password" id="mb-pw-old" inputmode="numeric" maxlength="6" autocomplete="current-password"></div>
        <div class="mb-form-field"><label for="mb-pw-new">新密碼</label><input type="password" id="mb-pw-new" inputmode="numeric" maxlength="6" autocomplete="new-password"></div>
        <div class="mb-form-field"><label for="mb-pw-new2">確認新密碼</label><input type="password" id="mb-pw-new2" inputmode="numeric" maxlength="6" autocomplete="new-password"></div>
        <button class="mb-pw-btn" id="mb-pw-submit" type="button">更新密碼</button>
        <div class="mb-au-err" id="mb-pw-err"></div></div>`;
    const oldEl = el.querySelector('#mb-pw-old');
    const newEl = el.querySelector('#mb-pw-new');
    const new2El = el.querySelector('#mb-pw-new2');
    [oldEl, newEl, new2El].forEach((inp) => inp.addEventListener('input', () => {
      inp.value = inp.value.replace(/\D/g, '').slice(0, 6);
    }));
    el.querySelector('#mb-pw-submit').addEventListener('click', async () => {
      const oldp = oldEl.value, np = newEl.value, np2 = new2El.value;
      const err = el.querySelector('#mb-pw-err');
      err.textContent = '';
      if (!isValidPin(np)) { err.textContent = '新密碼需為 6 位數字'; return; }
      if (np !== np2) { err.textContent = '兩次新密碼不一致'; return; }
      try {
        const { status } = await api.changeMyPassword(oldp, np);
        if (status === 200) { mbToast('密碼已更新'); oldEl.value = ''; newEl.value = ''; new2El.value = ''; }
        else err.textContent = '更新失敗（舊密碼可能不正確）';
      } catch { err.textContent = '更新失敗，請重試'; }
    });
  }

  // 月結：原生月結設定唯讀卡（🔒，資料同 admin.js renderClosing）
  // ＋範圍標籤＋重用 renderMonthReport 交叉表（門市由抬頭選店 state.storeId 鎖定）
  async function renderMonthPane(el) {
    let periods = [];
    let selPeriodId = null;
    el.innerHTML = `
      <div class="mb-month-head" id="mb-month-head"><h2>本期</h2></div>
      <div class="mb-closing-card" id="mb-closing"><div class="mb-empty-state" style="display:block">載入中…</div></div>
      <div class="mb-month-scope" id="mb-month-scope"></div>
      <div class="mb-field mb-month-period" id="mb-month-period"></div>
      <div class="mb-admin-embed" id="mb-report-wrap"></div>`;
    // 月結設定唯讀卡（資料同 admin.js renderClosing：getSettings + list[0]=當期）
    try {
      const [{ status: s1, data: st }, { status: s2, data: pl }] =
        await Promise.all([periodsApi.getSettings(), periodsApi.list()]);
      const head = el.querySelector('#mb-month-head');
      const box = el.querySelector('#mb-closing');
      if (s1 === 200 && st.status === 'ok' && s2 === 200 && pl.status === 'ok') {
        periods = pl.periods || [];
        const cur = periods[0] || null;
        selPeriodId = cur ? cur.id : null;
        const stLabel = { open: '進行中', closing: '寬限期', closed: '已封月' }[cur && cur.status] || (cur ? cur.status : '');
        head.innerHTML = `<h2>${cur ? escapeHtml(cur.label) : '本期'}</h2>${cur ? `<span class="mb-badge${cur.status === 'open' ? ' mb-badge-open' : ''}">${escapeHtml(stLabel)}</span>` : ''}`;
        box.innerHTML = `
          <div class="mb-ro-head"><h3>月結設定</h3><span class="mb-ro-lock">🔒 唯讀（僅會計可改）</span></div>
          <div class="mb-kv"><span class="k">月結日</span><span class="v">每月 ${escapeHtml(String(st.period_close_day))} 日</span></div>
          <div class="mb-kv"><span class="k">鎖定偏移</span><span class="v">封月後 ${escapeHtml(String(st.period_lock_offset_hours))} 小時</span></div>
          <div class="mb-kv"><span class="k">日期分界</span><span class="v">台灣日曆日 00:00（班別/月結歸屬依結班）</span></div>`;
      } else {
        box.innerHTML = '<div class="mb-empty-state" style="display:block">月結設定載入失敗</div>';
      }
    } catch { el.querySelector('#mb-closing').innerHTML = '<div class="mb-empty-state" style="display:block">月結設定載入失敗</div>'; }
    // 範圍標籤 + 月份下拉 + 月報表交叉表（重用 renderMonthReport，門市由抬頭選店鎖定）
    const scope = el.querySelector('#mb-month-scope');
    scope.textContent = state.storeId == null
      ? '月報表：全部門市（左右滑動看各店欄位）'
      : `月報表：門市 ${(state.stores.find((s) => s.id === state.storeId) || {}).code || ''}`;
    // 月份下拉（比照桌面 admin.js renderReport；periods 新到舊、[0]=當期；無期別則隱藏、報表走當期）
    const PERIOD_ST = { open: '進行中', closing: '寬限期', closed: '已封月' };
    const perWrap = el.querySelector('#mb-month-period');
    if (periods.length) {
      perWrap.innerHTML = `<label>月份</label><select id="mb-report-period">${
        periods.map((p) => `<option value="${p.id}"${p.id === selPeriodId ? ' selected' : ''}>${escapeHtml(p.label)}（${PERIOD_ST[p.status] || escapeHtml(p.status)}）</option>`).join('')
      }</select>`;
    } else {
      perWrap.style.display = 'none';
    }
    const drawReport = () => renderMonthReport(el.querySelector('#mb-report-wrap'),
      { periodId: selPeriodId != null ? String(selPeriodId) : undefined,
        storeId: state.storeId != null ? String(state.storeId) : '', lockStore: true });
    drawReport();
    const perSel = el.querySelector('#mb-report-period');
    if (perSel) perSel.addEventListener('change', (e) => {
      selPeriodId = e.target.value ? parseInt(e.target.value, 10) : null;
      drawReport();
    });
  }
  function renderStoresPaneWrap(el) {
    renderStoresPane(el, { onChanged: refreshStores });   // 顯示切換/新增店後刷新抬頭選店
  }

  // 資安 tab 紅點：比照 employee_app.js setConfirmBadge，掛載時打一次取未讀數（前端不輪詢）。
  function setSecurityBadge(n) {
    const b = document.getElementById('mb-security-badge');
    if (!b) return;
    b.textContent = String(n);
    b.classList.toggle('zero', !n);
  }

  refreshStores().then(() => { renderPane(state.tab); });   // 進站預設月結
  // 掛載時一次性取資安未讀數（非切進資安 tab 也要看到紅點）；不輪詢。
  api.securityOverview().then(({ data }) => {
    if (data && typeof data.unack_count === 'number') setSecurityBadge(data.unack_count);
  }).catch(() => {});
}
