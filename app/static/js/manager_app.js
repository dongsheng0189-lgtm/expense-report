// 主管手機殼（UI 重塑 2026-07）：抬頭 + 可橫捲主分頁 + 5 pane + 常駐 action bar（僅稽核）。
// 取代主管原本與經理共用的桌面側邊欄工作台（admin.js showAdminPanel）。經理仍走 admin.js。
import { escapeHtml, isValidPin } from './admin_util.js';
import { api } from './admin_api.js';
import { mbToast, stopPaneCamera, postJSON, wireFontScale } from './mb_util.js';
import { renderAuditPane, wireActionBar, shouldShowActionBar } from './manager_audit_mobile.js'; // Task 2/3 提供
import { renderLogs } from './admin_logs.js';       // Task 4 接
import { renderAccounts } from './admin_accounts.js'; // Task 4 接
import { renderDevices } from './admin_devices.js';   // Task 4 接

const root = () => document.getElementById('modal-root');
const TABS = ['audit', 'logs', 'accounts', 'devices', 'mypw'];
const LABELS = { audit: '稽核', logs: '操作記錄', accounts: '帳號', devices: '裝置', mypw: '我的密碼' };

export function showManagerApp(identity) {
  const state = { tab: 'audit', stores: [] };

  const paneHtml = TABS.map((t) =>
    `<section class="mb-pane${t === 'audit' ? ' active' : ''}" id="mb-pane-${t}" aria-label="${LABELS[t]}"></section>`).join('');
  // mypw 不放進底部分頁列（頂部 🔑 icon 已可改密碼）；仍保留 pane 供 icon 開啟。
  const tabBtns = TABS.filter((t) => t !== 'mypw').map((t) =>
    `<button class="mb-toptab${t === 'audit' ? ' active' : ''}" data-tab="${t}" type="button">${LABELS[t]}</button>`).join('');

  root().innerHTML = `
    <div class="mb-app" id="mb-app">
      <header class="mb-appbar">
        <div class="mb-who" id="mb-who">
          <span><span class="mb-name">${escapeHtml(identity.name)}</span><span class="mb-sub">主管</span></span>
        </div>
        <div class="mb-appbar-actions">
          <button class="mb-icon-btn mb-fs-btn" id="mb-fontsize" title="字級大小" aria-label="字級大小">字</button>
          <button class="mb-icon-btn" id="mb-mypw" title="我的密碼" aria-label="我的密碼">🔑</button>
          <button class="mb-icon-btn" id="mb-logout" title="登出" aria-label="登出">⎋</button>
        </div>
      </header>
      <nav class="mb-toptabs" role="tablist" aria-label="主功能">${tabBtns}</nav>
      <main class="mb-content">${paneHtml}</main>
      <div class="mb-actionbar" id="mb-actionbar" hidden></div>
      <div class="mb-toast" id="mb-toast" role="status" aria-live="polite"></div>
    </div>`;

  const panes = {};
  TABS.forEach((t) => { panes[t] = document.getElementById('mb-pane-' + t); });
  const actionbar = document.getElementById('mb-actionbar');
  // action bar（交班/結班 + 當前班即時小計）顯示條件見 shouldShowActionBar：
  // 待稽核一律有；總表查詢只有在看「當前這一班」時才有（翻到過去的營業日就隱藏，
  // 否則會讓人以為是在對所看的那天交班/結班）。狀態由 renderAuditPane 的 onSubTab 回報。
  let auditSub = 'pending';
  let summaryIsCurrent = false;
  const syncActionBar = () => {
    actionbar.hidden = !(state.tab === 'audit'
                         && shouldShowActionBar({ sub: auditSub, summaryIsCurrent }));
  };

  const reload = () => renderPane(state.tab);
  const refreshStores = async () => {
    try { const { data } = await api.getStores(); state.stores = (data && data.stores) || []; }
    catch { state.stores = []; }
    // 抬頭店徽：由 identity.store_id 查本店 code（查不到就不顯示，不造假）
    const mine = state.stores.find((s) => s.id === identity.store_id);
    const who = document.getElementById('mb-who');
    const badge = mine && mine.code
      ? `<span class="mb-store-badge">${escapeHtml(mine.code)}</span>` : '';
    who.innerHTML = `${badge}<span><span class="mb-name">${escapeHtml(identity.name)}</span><span class="mb-sub">主管</span></span>`;
  };
  const ctx = () => ({ identity, storeId: null, stores: state.stores, api, reload, refreshStores });

  function renderPane(name) {
    const el = panes[name];
    if (name === 'audit') {
      renderAuditPane(el, {
        onSubtotalChange: paintSubtotal,
        onSubTab: (sub, isCurrent) => { auditSub = sub; summaryIsCurrent = !!isCurrent; syncActionBar(); },
      });
    } else if (name === 'logs') {
      el.innerHTML = '<div class="mb-pane-title" style="padding:12px 14px 0">操作記錄</div><div class="mb-admin-embed"></div>';
      renderLogs(el.querySelector('.mb-admin-embed'), identity, null); // Task 4：主管本店，storeId=null
    } else if (name === 'accounts') {
      el.innerHTML = '<div class="mb-pane-title" style="padding:12px 14px 0">帳號</div><div class="mb-admin-embed"></div>';
      renderAccounts(el.querySelector('.mb-admin-embed'), ctx());      // Task 4
    } else if (name === 'devices') {
      el.innerHTML = '<div class="mb-pane-title" style="padding:12px 14px 0">裝置</div><div class="mb-admin-embed"></div>';
      renderDevices(el.querySelector('.mb-admin-embed'), ctx());       // Task 4
    } else if (name === 'mypw') {
      renderMyPasswordPane(el);                    // Task 5
    }
  }

  function showTab(name) {
    if (!panes[name] || name === state.tab) return;
    stopPaneCamera(panes[state.tab]);
    state.tab = name;
    document.querySelectorAll('.mb-toptab').forEach((t) => t.classList.toggle('active', t.dataset.tab === name));
    Object.entries(panes).forEach(([k, el]) => el.classList.toggle('active', k === name));
    if (name !== 'audit') { auditSub = 'pending'; summaryIsCurrent = false; }   // 離開稽核就重置
    syncActionBar();
    document.querySelector('.mb-content').scrollTop = 0;
    renderPane(name);
  }
  function paintSubtotal(open, pending) {
    const b = actionbar.querySelector('#mb-ab-total');
    const c = actionbar.querySelector('#mb-ab-count');
    if (b) b.textContent = open ? open.subtotalText : '$0';
    if (c) c.textContent = open ? String(open.count) : '0';
    // 「待打勾」跟即時小計並排顯示，不動小計本身的口徑（仍只算已打勾）；
    // 讓主管一眼看出這班大概收了多少（已打勾+待打勾），不用等單子全打完勾才有數字。
    const pb = actionbar.querySelector('#mb-ab-pending-total');
    const pc = actionbar.querySelector('#mb-ab-pending-count');
    if (pb) pb.textContent = pending ? pending.subtotalText : '0';
    if (pc) pc.textContent = pending ? String(pending.count) : '0';
  }

  document.querySelectorAll('.mb-toptab').forEach((t) => t.addEventListener('click', () => showTab(t.dataset.tab)));
  document.getElementById('mb-mypw').addEventListener('click', () => showTab('mypw'));
  wireFontScale();
  document.getElementById('mb-logout').addEventListener('click', async () => {
    stopPaneCamera(panes[state.tab]);
    await postJSON('/auth/logout');
    location.reload();
  });

  // 建立 action bar 內容（Task 2 wireActionBar 接手交班/結班/取消 + 小計）
  actionbar.innerHTML = `
    <div class="mb-ab-sub"><span>當前班即時小計</span>
      <span><b id="mb-ab-total" class="num">$0</b>（<span id="mb-ab-count" class="num">0</span> 筆）</span></div>
    <div class="mb-ab-sub mb-ab-sub-pending"><span>待打勾</span>
      <span><b id="mb-ab-pending-total" class="num">0</b>（<span id="mb-ab-pending-count" class="num">0</span> 筆）</span></div>
    <div class="mb-ab-btns">
      <button class="mb-ab-btn mb-ab-primary" id="mb-ab-shift" type="button">交班</button>
      <button class="mb-ab-btn mb-ab-primary" id="mb-ab-day" type="button">結班</button>
    </div>
    <span class="mb-ab-err" id="mb-ab-err"></span>`;

  // 我的密碼 pane（Task 5 實作；沿用 admin.js renderMyPassword 的 api.changeMyPassword 流程，
  // 密碼規則對齊後端 /admin/me/password：6 位數字 PIN，見 admin_util.js isValidPin）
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
      const oldp = oldEl.value;
      const np = newEl.value;
      const np2 = new2El.value;
      const err = el.querySelector('#mb-pw-err');
      err.textContent = '';
      if (!isValidPin(np)) { err.textContent = '新密碼需為 6 位數字'; return; }
      if (np !== np2) { err.textContent = '兩次新密碼不一致'; return; }
      try {
        const { status } = await api.changeMyPassword(oldp, np);
        if (status === 200) {
          mbToast('密碼已更新');
          oldEl.value = ''; newEl.value = ''; new2El.value = '';
        } else {
          err.textContent = '更新失敗（舊密碼可能不正確）';
        }
      } catch {
        err.textContent = '更新失敗，請重試';
      }
    });
  }

  refreshStores().then(() => {
    renderPane('audit');           // 進站預設稽核
    syncActionBar();
    wireActionBar(actionbar, { onSubtotalChange: paintSubtotal }); // Task 2 提供；Task 1 若尚未有可先 no-op
  });
}
