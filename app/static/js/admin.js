import { api } from './admin_api.js';
import { isValidPin, escapeHtml } from './admin_util.js';
import { renderAccounts } from './admin_accounts.js';
import { renderDevices } from './admin_devices.js';
import { renderAudit } from './admin_audit.js';
import { renderLogs } from './admin_logs.js';
import { renderMonthReport } from './month_report.js';
import { periodsApi } from './periods_api.js';
import { wkConfirm } from './wk_modal.js';
import { renderSecurity } from './admin_security.js';

const root = () => document.getElementById('modal-root');

export async function showAdminPanel(identity) {
  const isSuper = identity.role === 'super_admin';
  const state = { tab: isSuper ? 'report' : 'audit', storeId: null, stores: [] };

  // 先抓店清單（供調店切換 + 分頁下拉）
  try {
    const { status, data } = await api.getStores();
    if (status === 200 && data.status === 'ok') state.stores = data.stores;
  } catch (e) { /* 靜默：分頁自行處理空清單 */ }

  // super_admin 稽核/查詢一律看單一店（不做跨店彙整）：預設上次選的店，否則第一家。
  if (isSuper) {
    const saved = parseInt(localStorage.getItem('admin_store_id'), 10);
    const validSaved = state.stores.find((s) => s.id === saved);
    state.storeId = validSaved ? saved : (state.stores[0] ? state.stores[0].id : null);
  }

  const tabs = [
    ...(isSuper ? [{ key: 'report', label: '月報表' }] : []),
    { key: 'audit', label: '稽核', ro: isSuper },
    ...(isSuper ? [{ key: 'stores', label: '店別管理' }] : []),
    ...(isSuper ? [{ key: 'closing', label: '月結設定', ro: true }] : []),
    { key: 'accounts', label: '帳號' },
    { key: 'devices', label: '裝置' },
    ...(isSuper ? [{ key: 'security', label: '資安' }] : []),
    { key: 'logs', label: '操作記錄' },
    { key: 'mypw', label: '我的密碼' },
  ];

  // nav icon：report/audit/stores/closing/password 取自原型 manager-desktop.html:494-510；
  // accounts/devices/logs 用同風格簡單 stroke icon（人/手機/清單）
  const TAB_ICONS = {
    report: '<path d="M4 20V10M10 20V4M16 20v-7M21 20H3"/>',
    audit: '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M8.5 11l1.8 1.8 3.4-3.4"/>',
    stores: '<path d="M3 9l1.5-5h15L21 9M3 9v11h18V9M3 9h18M9 20v-6h6v6"/>',
    closing: '<rect x="3" y="4" width="18" height="17" rx="2"/><path d="M3 9h18M8 2v4M16 2v4"/>',
    accounts: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 4-7 8-7s8 3 8 7"/>',
    devices: '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
    logs: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
    security: '<path d="M12 3l7 3v5c0 4.6-3 8.4-7 10-4-1.6-7-5.4-7-10V6z"/><path d="M9.5 12l1.8 1.8L15 10"/>',
    mypw: '<rect x="4" y="10" width="16" height="10" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
  };

  function shellHtml() {
    const scope = isSuper ? `
      <div class="wk-store-scope">
        <label class="wk-store-scope-label" for="ap-store">門市範圍（稽核＋月報表）</label>
        <select class="wk-store-scope-sel" id="ap-store" aria-label="選擇門市，同時決定稽核與月報表範圍">
          <option value=""${state.storeId == null ? ' selected' : ''}>全部門市</option>
          ${state.stores.filter((s) => s.viewable !== false).map((s) => `<option value="${s.id}"${s.id === state.storeId ? ' selected' : ''}>${escapeHtml(s.code)}</option>`).join('')}
        </select>
      </div>` : '';
    const navBtns = tabs.map((t) =>
      `<button class="wk-nav-item" data-tab="${t.key}"${t.key === state.tab ? ' aria-current="page"' : ''} type="button"><span class="wk-nav-ico"><svg viewBox="0 0 24 24">${TAB_ICONS[t.key] || ''}</svg></span>${escapeHtml(t.label)}${t.ro ? '<span class="wk-nav-ro">🔒</span>' : ''}</button>`
    ).join('');
    const roleLabel = isSuper ? '經理・跨店管理' : '主管';
    return `
      <div class="wk-app">
        <aside class="wk-sidebar">
          <div class="wk-brand"><div class="wk-brand-name">雜支管理</div><div class="wk-brand-sub">${isSuper ? '經理工作台' : '主管工作台'}</div></div>
          ${scope}
          <nav class="wk-nav" aria-label="主導覽">${navBtns}</nav>
          <div class="wk-side-foot">
            <div class="wk-side-user"><span class="wk-avatar">${escapeHtml(identity.name.slice(0, 1))}</span>
              <div><div class="wk-side-user-name">${escapeHtml(identity.name)}</div><div class="wk-side-user-role">${roleLabel}</div></div></div>
            <button class="wk-btn wk-btn-secondary" id="ap-logout" type="button">登出</button>
          </div>
        </aside>
        <main class="wk-main"><div id="ap-body"></div></main>
      </div>`;
  }

  function ctx() {
    return {
      identity,
      storeId: state.storeId,
      stores: state.stores,
      api,
      reload: renderActiveTab,
      refreshStores: refreshStores,
    };
  }

  async function refreshStores() {
    try {
      const { status, data } = await api.getStores();
      if (status === 200 && data.status === 'ok') state.stores = data.stores;
    } catch (e) { /* 靜默 */ }
    // 重畫店別下拉（保留當前選擇）
    const sel = document.getElementById('ap-store');
    if (sel) {
      const cur = sel.value;
      sel.innerHTML = `<option value="">全部門市</option>` +
        state.stores.filter((s) => s.viewable !== false).map((s) => `<option value="${s.id}">${escapeHtml(s.code)}</option>`).join('');
      sel.value = cur;
    }
  }

  function renderMyPassword(container) {
    container.innerHTML = `
      <div class="wk-toolbar"><div class="wk-toolbar-row"><span class="wk-toolbar-title">我的密碼</span>
        <span class="wk-filter-label">變更登入用 6 位數密碼</span></div></div>
      <div class="wk-page-body"><div class="wk-card wk-pw-card"><div class="wk-card-body">
        <div class="wk-pw-field"><label for="mp-old">舊密碼</label>
          <input class="wk-input wk-pw-input" id="mp-old" type="password" inputmode="numeric" maxlength="6" autocomplete="off" placeholder="••••••"></div>
        <div class="wk-pw-field"><label for="mp-new">新密碼</label>
          <input class="wk-input wk-pw-input" id="mp-new" type="password" inputmode="numeric" maxlength="6" autocomplete="off" placeholder="••••••">
          <span class="help">6 位數字，變更後其他裝置需重新登入。</span></div>
        <button class="wk-btn wk-btn-primary" id="mp-submit" type="button">變更密碼</button>
        <div class="wk-msg" id="mp-msg"></div>
      </div></div></div>`;
    const old = container.querySelector('#mp-old');
    const neu = container.querySelector('#mp-new');
    const msg = container.querySelector('#mp-msg');
    [old, neu].forEach((el) => el.addEventListener('input', () => {
      el.value = el.value.replace(/\D/g, '').slice(0, 6);
    }));
    container.querySelector('#mp-submit').addEventListener('click', async () => {
      msg.textContent = '';
      if (!isValidPin(neu.value)) { msg.textContent = '新密碼需為 6 位數字'; return; }
      try {
        const { status, data } = await api.changeMyPassword(old.value, neu.value);
        if (status === 200 && data.status === 'ok') {
          msg.style.color = '#2e7d32'; msg.textContent = '已變更';
          old.value = ''; neu.value = '';
        } else if (data.message === 'wrong old password' || status === 400) {
          msg.style.color = '#c62828'; msg.textContent = '舊密碼錯誤或格式不符';
        } else {
          msg.style.color = '#c62828'; msg.textContent = '變更失敗';
        }
      } catch (e) {
        msg.style.color = '#c62828'; msg.textContent = '變更失敗，請重試';
      }
    });
  }

  function renderStores(container) {
    // 僅 super_admin 進得來（tab 不對其他角色顯示）
    const rows = state.stores.map((s) => {
      const view = s.viewable !== false, conn = s.active !== false;
      const st = conn ? '<span class="wk-badge wk-badge-open">連線中</span>' : '<span class="wk-badge wk-badge-bad">已關閉</span>';
      const linkBtn = conn
        ? `<button class="wk-btn wk-btn-danger-soft" data-conn="${s.id}" data-active="1" type="button">關閉對外連結</button>`
        : `<button class="wk-btn wk-btn-ok-soft" data-conn="${s.id}" data-active="0" type="button">開啟對外連結</button>`;
      const ips = Array.isArray(s.allowed_ips) ? s.allowed_ips : [];
      const ipsText = ips.length ? escapeHtml(ips.join(', ')) : '未設定（該店員工/主管將被擋）';
      return `<tr>
        <td><span class="wk-sc-code">${escapeHtml(s.code)}</span></td>
        <td>${st}</td>
        <td><label class="wk-chk-inline"><input type="checkbox" class="st-viewable" data-id="${s.id}"${view ? ' checked' : ''}>顯示於我的選單／月報表<span class="wk-chk-note">${view ? '（僅影響你自己）' : '（已對你隱藏，不影響營運/他人）'}</span></label></td>
        <td>${linkBtn}</td>
        <td class="wk-store-ip-cell">
          <div class="wk-store-ip-cur">${ipsText}</div>
          <div class="wk-store-ip-edit">
            <input class="wk-input wk-store-ip-input" data-id="${s.id}" type="text" autocomplete="off"
              placeholder="逗號分隔 IP/CIDR" value="${escapeHtml(ips.join(', '))}" aria-label="${escapeHtml(s.code)} 允許 IP">
            <button class="wk-btn wk-btn-primary" data-ip-save="${s.id}" type="button">儲存</button>
            <button class="wk-btn wk-btn-secondary" data-ip-cur="${s.id}" type="button">設為目前 IP</button>
          </div>
        </td>
      </tr>`;
    }).join('');
    container.innerHTML = `
      <div class="wk-toolbar"><div class="wk-toolbar-row"><span class="wk-toolbar-title">店別管理</span>
        <span class="wk-filter-label">「檢視顯示」與「對外連結」為兩個獨立控制，僅經理可改</span></div></div>
      <div class="wk-page-body">
        <div class="wk-card"><div class="table-wrap"><table class="wk-store-table">
          <thead><tr><th style="width:110px">店別</th><th style="width:120px">對外狀態</th><th>檢視顯示（選單／月報表）</th><th>對外連結（kill-switch）</th><th>地點限定 IP</th></tr></thead>
          <tbody id="store-tbody">${rows || '<tr><td colspan="5" class="wk-empty">尚無店別</td></tr>'}</tbody>
        </table></div></div>
        <div class="wk-grid-2">
          <div class="wk-card"><div class="wk-card-head"><span class="wk-card-title">新增店</span></div>
            <div class="wk-card-body"><div class="wk-add-row">
              <input class="wk-input" id="st-code" maxlength="2" placeholder="店別英文代號（≤2 字母，如 TN）" autocomplete="off">
              <button class="wk-btn wk-btn-primary" id="st-add" type="button">新增</button>
            </div><div class="wk-msg" id="st-msg"></div></div></div>
          <div class="wk-card"><div class="wk-card-body wk-legend-hint">
            「<b>檢視顯示</b>」打勾＝這家店會出現在選店選單／月報表；取消只是隱藏，不影響營運。<br>
            「<b>對外連結</b>」關閉＝該店所有人員／主管立即被擋在計算機最外層（真正停用該店）。<br>
            「<b>地點限定 IP</b>」＝員工／主管只能從清單內 IP/CIDR 登入使用；未設定視同該店全被擋（fail-closed）。會計／經理不受限。<br>兩兩互不影響，可各自單獨切換。
          </div></div>
        </div>
      </div>`;
    const msg = container.querySelector('#st-msg');
    // 檢視顯示：打勾方框（顯示/隱藏於檢視，不影響營運）
    container.querySelectorAll('input.st-viewable').forEach((cb) => {
      cb.addEventListener('change', async () => {
        msg.textContent = '';
        const id = parseInt(cb.dataset.id, 10);
        const next = cb.checked;
        try {
          const { status, data } = await api.setStoreViewable(id, next);
          if (!(status === 200 && data.status === 'ok')) {
            cb.checked = !next;
            msg.style.color = '#c62828'; msg.textContent = '切換失敗';
          } else { await refreshStores(); renderActiveTab(); }
        } catch (e) {
          cb.checked = !next;
          msg.style.color = '#c62828'; msg.textContent = '切換失敗，請重試';
        }
      });
    });
    // 對外連結 kill-switch：關閉走 wkConfirm modal（取代 confirm）
    container.querySelectorAll('button[data-conn]').forEach((b) => {
      b.addEventListener('click', async () => {
        msg.textContent = '';
        const id = parseInt(b.dataset.conn, 10);
        const next = b.dataset.active !== '1';   // 目前連線→關閉(false)；目前關閉→開啟(true)
        const s = state.stores.find((x) => x.id === id) || {};
        if (!next && !(await wkConfirm({
          title: `關閉 ${s.code} 對外連結？`,
          desc: `關閉後，${s.code} 所有人員／主管會立即被擋在計算機最外層（真正停用該店）。確定要關閉嗎？`,
          okLabel: '確定關閉', danger: true,
        }))) return;
        try {
          const { status, data } = await api.setStoreActive(id, next);
          if (status === 200 && data.status === 'ok') { await refreshStores(); renderActiveTab(); }
          else { msg.style.color = '#c62828'; msg.textContent = '切換失敗'; }
        } catch (e) { msg.style.color = '#c62828'; msg.textContent = '切換失敗，請重試'; }
      });
    });
    // 地點限定 IP：儲存（覆蓋整份清單）
    container.querySelectorAll('button[data-ip-save]').forEach((b) => {
      b.addEventListener('click', async () => {
        msg.textContent = '';
        const id = parseInt(b.dataset.ipSave, 10);
        const input = container.querySelector(`input.wk-store-ip-input[data-id="${id}"]`);
        const ips = (input.value || '').split(',').map((x) => x.trim()).filter(Boolean);
        try {
          const { status, data } = await api.setStoreAllowedIps(id, ips);
          if (status === 200 && data.status === 'ok') { await refreshStores(); renderActiveTab(); }
          else { msg.style.color = '#c62828'; msg.textContent = (data && data.message) || '更新失敗'; }
        } catch (e) { msg.style.color = '#c62828'; msg.textContent = '更新失敗，請重試'; }
      });
    });
    // 地點限定 IP：把目前這條網路加入允許清單
    // 注意：成功後不呼叫 renderActiveTab()（會整段 innerHTML 重繪、蓋掉 #st-msg 剛設的提示，
    // 跟其餘 handler 的「先設訊息、必失效」問題一樣），改為就地更新該列 + state.stores，讓提示看得到。
    container.querySelectorAll('button[data-ip-cur]').forEach((b) => {
      b.addEventListener('click', async () => {
        msg.textContent = '';
        const id = parseInt(b.dataset.ipCur, 10);
        try {
          const { status, data } = await api.addCurrentStoreIp(id);
          if (status === 200 && data.status === 'ok') {
            const ips = data.allowed_ips || [];
            state.stores = state.stores.map((x) => (x.id === id ? { ...x, allowed_ips: ips } : x));
            const input = container.querySelector(`input.wk-store-ip-input[data-id="${id}"]`);
            const cell = input && input.closest('td.wk-store-ip-cell');
            if (cell) {
              cell.querySelector('.wk-store-ip-cur').textContent = ips.length ? ips.join(', ') : '未設定（該店員工/主管將被擋）';
              input.value = ips.join(', ');
            }
            msg.style.color = '#2e7d32'; msg.textContent = `已加入目前 IP：${data.added}`;
          } else { msg.style.color = '#c62828'; msg.textContent = (data && data.message) || '加入失敗'; }
        } catch (e) { msg.style.color = '#c62828'; msg.textContent = '加入失敗，請重試'; }
      });
    });
    container.querySelector('#st-add').addEventListener('click', async () => {
      msg.textContent = '';
      const raw = container.querySelector('#st-code').value.trim().toUpperCase();
      if (!/^[A-Z]{1,2}$/.test(raw)) { msg.style.color = '#c62828'; msg.textContent = '店別代號需為 1–2 個英文字母'; return; }
      if (state.stores.some((s) => s.code === raw)) { msg.style.color = '#c62828'; msg.textContent = '店別已存在'; return; }
      try {
        // 店別以英文代碼為唯一識別；name 帶同 code（後端 name 缺省亦等於 code）
        const { status, data } = await api.createStore(raw, raw);
        if (status === 200 && data.status === 'ok') {
          await refreshStores();
          renderActiveTab();
        } else if (status === 409) {
          msg.style.color = '#c62828'; msg.textContent = '店別已存在';
        } else {
          msg.style.color = '#c62828'; msg.textContent = '新增失敗';
        }
      } catch (e) {
        msg.style.color = '#c62828'; msg.textContent = '新增失敗，請重試';
      }
    });
  }

  // 月報表（super_admin only）：跟隨側欄的門市範圍選單（同一個選店同時管稽核與月結），
  // 並在工具列鏡像同一個選店（兩處操作即時互相同步，改哪一個都一樣）。
  // 選特定店→只看該店；選「全部門市」(storeId null)→各店攤開。
  // 月結期別清單（給月報表月份下拉用）：新到舊，[0]=當期。首次進月報表才抓、之後快取。
  async function ensurePeriods() {
    if (state.periods) return;
    state.periods = [];
    try {
      const { status, data } = await periodsApi.list();
      if (status === 200 && data.status === 'ok') state.periods = data.periods || [];
    } catch (e) { /* 靜默：無期別時月份下拉顯示「當期」 */ }
    if (state.periodId == null && state.periods[0]) state.periodId = state.periods[0].id;
  }

  const PERIOD_ST = { open: '進行中', closing: '寬限期', closed: '已封月' };

  async function renderReport(container) {
    await ensurePeriods();
    const scopeOpts = `<option value=""${state.storeId == null ? ' selected' : ''}>全部門市</option>` +
      state.stores.filter((s) => s.viewable !== false).map((s) => `<option value="${s.id}"${s.id === state.storeId ? ' selected' : ''}>${escapeHtml(s.code)}</option>`).join('');
    const periodOpts = state.periods.length
      ? state.periods.map((p) => `<option value="${p.id}"${p.id === state.periodId ? ' selected' : ''}>${escapeHtml(p.label)}（${PERIOD_ST[p.status] || escapeHtml(p.status)}）</option>`).join('')
      : '<option value="">當期</option>';
    const label = state.storeId == null ? '全部門市' : `門市 ${escapeHtml((state.stores.find((s) => s.id === state.storeId) || {}).code || '')}`;
    container.innerHTML = `
      <div class="wk-toolbar"><div class="wk-toolbar-row">
        <span class="wk-toolbar-title">月報表</span>
        <span class="wk-spacer"></span>
        <label class="wk-filter-label">月份</label>
        <select class="wk-select" id="report-period-sel">${periodOpts}</select>
        <label class="wk-filter-label">範圍</label>
        <select class="wk-select" id="report-scope-sel">${scopeOpts}</select>
      </div></div>
      <div class="wk-page-body"><div class="wk-card">
        <div class="wk-card-head"><span class="wk-card-title">店 × 科目 交叉表</span>
          <span class="wk-badge wk-badge-scope" id="report-scope-badge">${label}</span></div>
        <div class="table-wrap" id="report-wrap"></div>
        <div class="wk-report-note">金額單位：新台幣。僅計入「已核銷」單據；退回與挪期不列入。負數以紅字顯示。</div>
      </div></div>`;
    const draw = () => renderMonthReport(container.querySelector('#report-wrap'),
      { periodId: state.periodId != null ? String(state.periodId) : undefined,
        storeId: state.storeId != null ? String(state.storeId) : '', lockStore: true });
    draw();
    const periodSel = container.querySelector('#report-period-sel');
    if (periodSel) periodSel.addEventListener('change', (e) => {
      state.periodId = e.target.value ? parseInt(e.target.value, 10) : null;
      draw();
    });
    container.querySelector('#report-scope-sel').addEventListener('change', (e) => {
      state.storeId = e.target.value ? parseInt(e.target.value, 10) : null;
      if (state.storeId != null) localStorage.setItem('admin_store_id', String(state.storeId));
      else localStorage.removeItem('admin_store_id');
      const side = document.getElementById('ap-store'); if (side) side.value = e.target.value;
      renderReport(container);
    });
  }

  // 月結設定（super_admin only）：唯讀顯示月結日/鎖定偏移（不提供編輯，後端 PATCH 對經理亦 403）。
  // 只放後端確有回傳的欄位（label/start/end/status），不自行推算封月時刻（避免露錯時間）。
  async function renderClosing(container) {
    container.innerHTML = `
      <div class="wk-toolbar"><div class="wk-toolbar-row">
        <span class="wk-toolbar-title">月結設定</span>
        <span class="wk-badge wk-badge-locked">🔒 唯讀</span>
      </div></div>
      <div class="wk-page-body">
        <div class="wk-ro-banner"><span>月結設定僅供檢視——只有<b>會計</b>可修改月結日與鎖定偏移。如需調整請聯絡會計。</span></div>
        <div class="wk-grid-2" id="closing-cards"><div class="wk-empty">載入中…</div></div>
      </div>`;
    const cards = container.querySelector('#closing-cards');
    try {
      const [{ status: s1, data: st }, { status: s2, data: pl }] =
        await Promise.all([periodsApi.getSettings(), periodsApi.list()]);
      if (s1 !== 200 || st.status !== 'ok' || s2 !== 200 || pl.status !== 'ok') {
        cards.innerHTML = '<div class="wk-empty">載入失敗，請重試</div>';
        return;
      }
      const cur = (pl.periods || [])[0] || null; // 清單新到舊，[0]=最新一期
      const closeDay = st.period_close_day, lockH = st.period_lock_offset_hours;
      const stLabel = { open: '進行中', closing: '寬限期', closed: '已封月' }[cur && cur.status] || (cur ? cur.status : '');
      cards.innerHTML = `
        <div class="wk-card wk-ro-card"><div class="wk-card-head"><span class="wk-card-title">目前設定</span>
          <span class="wk-badge wk-badge-locked">僅會計可改</span></div>
          <div class="wk-card-body">
            <div class="wk-kv-row"><span class="k">月結日</span><span class="v">每月 ${escapeHtml(String(closeDay))} 日</span></div>
            <div class="wk-kv-row"><span class="k">鎖定偏移</span><span class="v">封月後 ${escapeHtml(String(lockH))} 小時</span></div>
            <div class="wk-kv-row"><span class="k">日期分界</span><span class="v">台灣日曆日 00:00（班別/月結歸屬依結班）</span></div>
          </div></div>
        <div class="wk-card wk-ro-card"><div class="wk-card-head"><span class="wk-card-title">本期時程</span>
          <span class="wk-badge wk-badge-neutral">台灣時間</span></div>
          <div class="wk-card-body">
            <div class="wk-kv-row"><span class="k">期間</span><span class="v">${cur ? escapeHtml(cur.label) : '—'}</span></div>
            <div class="wk-kv-row"><span class="k">起訖</span><span class="v">${cur ? `${escapeHtml(cur.start_date)} – ${escapeHtml(cur.end_date)}` : '—'}</span></div>
            <div class="wk-kv-row"><span class="k">狀態</span><span class="v">${cur ? escapeHtml(stLabel) : '—'}</span></div>
          </div></div>`;
    } catch (e) {
      cards.innerHTML = '<div class="wk-empty">載入失敗，請重試</div>';
    }
  }

  function renderActiveTab() {
    const body = document.getElementById('ap-body');
    if (!body) return;
    const liveVid = body.querySelector('video');
    if (liveVid && liveVid.srcObject) {
      liveVid.srcObject.getTracks().forEach((t) => t.stop());
      liveVid.srcObject = null;
    }
    body.innerHTML = '';
    if (state.tab === 'accounts') renderAccounts(body, ctx());
    else if (state.tab === 'devices') renderDevices(body, ctx());
    else if (state.tab === 'audit') renderAudit(body, identity, state.storeId, state.stores);
    else if (state.tab === 'logs') renderLogs(body, identity, state.storeId);
    else if (state.tab === 'stores') renderStores(body);
    else if (state.tab === 'report') renderReport(body);
    else if (state.tab === 'closing') renderClosing(body);
    else if (state.tab === 'security') renderSecurity(body, {});
    else if (state.tab === 'mypw') renderMyPassword(body);
  }

  function mount() {
    root().innerHTML = shellHtml();
    document.getElementById('ap-logout').addEventListener('click', async () => {
      try { await fetch('/auth/logout', { method: 'POST' }); } catch (e) { /* ignore */ }
      location.reload();
    });
    const sel = document.getElementById('ap-store');
    if (sel) sel.addEventListener('change', () => {
      state.storeId = sel.value ? parseInt(sel.value, 10) : null;
      if (state.storeId != null) localStorage.setItem('admin_store_id', String(state.storeId));
      else localStorage.removeItem('admin_store_id');
      renderActiveTab();
    });
    root().querySelectorAll('.wk-nav-item').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.tab = btn.dataset.tab;
        root().querySelectorAll('.wk-nav-item').forEach((b) => b.removeAttribute('aria-current'));
        btn.setAttribute('aria-current', 'page');
        window.scrollTo(0, 0);
        renderActiveTab();
      });
    });
    renderActiveTab();
  }

  mount();
}
