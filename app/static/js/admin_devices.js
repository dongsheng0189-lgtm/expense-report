import {
  isValidPin, deviceStatusLabel, sortPendingFirst, roleLabel, escapeHtml,
} from './admin_util.js';
import { formatDateTimeTW } from './audit_util.js';
import { Camera } from './camera.js';

export function renderDevices(container, ctx) {
  const { identity, storeId, stores, api } = ctx;
  const isSuper = identity.role === 'super_admin';

  container.innerHTML = `
    <div id="dev-toolbar" class="wk-toolbar-row"></div>
    <div id="dev-list">載入中…</div>
    <div class="wk-msg" id="dev-msg"></div>`;
  const msg = container.querySelector('#dev-msg');
  const setMsg = (t, ok) => { msg.textContent = t; msg.style.color = ok ? '#2e7d32' : '#c62828'; };

  async function loadUsers() {
    try {
      const { status, data } = await api.getUsers(isSuper ? null : undefined);
      if (status === 200 && data.status === 'ok') return data.users;
    } catch (e) { /* ignore */ }
    return [];
  }

  async function loadList() {
    const listEl = container.querySelector('#dev-list');
    let devices = [];
    try {
      const { status, data } = await api.getDevices(isSuper ? storeId : undefined);
      if (status === 200 && data.status === 'ok') devices = data.devices;
      else { listEl.textContent = '無法載入裝置'; return; }
    } catch (e) { listEl.textContent = '無法載入裝置'; return; }

    const users = await loadUsers();
    const userName = (id) => (users.find((u) => u.id === id) || {}).name || id;
    const storeMap = Object.fromEntries(stores.map((s) => [s.id, s.code]));

    const rows = sortPendingFirst(devices).map((d) => {
      const label = deviceStatusLabel(d);
      const cls = d.is_revoked ? 'wk-badge-bad' : (d.is_approved ? 'wk-badge-open' : 'wk-badge-pending');
      const tail = (d.client_uid || '').slice(-6);
      const bound = d.bound_user_id ? userName(d.bound_user_id) : '—';
      const storeCode = d.store_id != null ? (storeMap[d.store_id] || d.store_id) : '—';
      const approveBtn = (!d.is_approved && !d.is_revoked)
        ? `<button class="wk-btn wk-btn-secondary" data-act="approve" type="button">核准</button>`
        : '';
      const actions = `${approveBtn}<button class="wk-btn wk-btn-danger-soft" data-act="delete" type="button">刪除</button>`;
      return `
        <tr data-did="${d.id}">
          <td data-label="裝置">${escapeHtml(d.device_name || 'Unknown')}</td>
          <td data-label="UID">…${escapeHtml(tail)}</td>
          <td data-label="店">${escapeHtml(String(storeCode))}</td>
          <td data-label="綁定">${escapeHtml(bound)}</td>
          <td data-label="註冊時間">${escapeHtml(formatDateTimeTW(d.created_at))}</td>
          <td data-label="狀態"><span class="wk-badge ${cls}">${label}</span></td>
          <td class="wk-rowbtns">${actions}</td>
        </tr>`;
    }).join('');

    listEl.innerHTML = `
      <div class="wk-card"><div class="table-wrap">
        <table class="wk-table">
          <thead><tr><th>裝置</th><th>UID</th><th>店</th><th>綁定</th><th>註冊時間</th><th>狀態</th><th>操作</th></tr></thead>
          <tbody>${rows || '<tr><td colspan="7">尚無裝置</td></tr>'}</tbody>
        </table>
      </div></div>`;

    listEl.querySelectorAll('tr[data-did]').forEach((tr) => {
      const did = parseInt(tr.dataset.did, 10);
      const ap = tr.querySelector('[data-act="approve"]');
      const del = tr.querySelector('[data-act="delete"]');
      if (ap) ap.addEventListener('click', () => showApprove(did, users));
      if (del) del.addEventListener('click', () => removeDevice(did));
    });

    // 頂部「清除待核准」：僅在有待核准（未認證）裝置時顯示
    const pendingCount = devices.filter((d) => !d.is_approved && !d.is_revoked).length;
    const toolbar = container.querySelector('#dev-toolbar');
    if (pendingCount > 0) {
      toolbar.innerHTML = `<button class="wk-btn wk-btn-danger-soft" id="dev-clear-pending" type="button">清除待核准（${pendingCount}）</button>`;
      toolbar.querySelector('#dev-clear-pending').addEventListener('click', () => clearPending(pendingCount));
    } else {
      toolbar.innerHTML = '';
    }
  }

  async function clearPending(count) {
    if (!confirm(`確定清除全部 ${count} 台待核准裝置？清除後裝置需重新註冊。`)) return;
    try {
      const { status, data } = await api.clearPendingDevices();
      if (status === 200 && data.status === 'ok') { setMsg(`已清除 ${data.cleared} 台待核准裝置`, true); await loadList(); }
      else if (status === 403) setMsg('無權限', false);
      else setMsg('清除失敗', false);
    } catch (e) { setMsg('清除失敗，請重試', false); }
  }

  function showApprove(did, users) {
    const roleOpts = '<option value="employee">員工</option><option value="manager">主管</option><option value="accountant">會計</option><option value="super_admin">經理</option>';
    const storeOptsCode = stores.map((s) => `<option value="${s.id}">${escapeHtml(s.code)}</option>`).join('');
    const ownCode = (stores.find((s) => s.id === identity.store_id) || {}).code || '';
    const bindUserOpts = (list) => (list.map((u) => `<option value="${u.id}">${escapeHtml(u.name)}（${roleLabel(u.role)}）</option>`).join('') || '<option value="">（無可綁定使用者）</option>');
    const bindStoreFilter = isSuper
      ? `<select class="wk-select" id="ap-bind-store"><option value="" selected>全部店</option>${storeOptsCode}</select>`
      : '';
    const newStoreSel = isSuper
      ? `<select class="wk-select" id="ap-nu-store"><option value="" selected>不選店</option>${storeOptsCode}</select>`
      : `<select class="wk-select" id="ap-nu-store" disabled><option value="${identity.store_id}">${escapeHtml(ownCode)}</option></select>`;
    const bd = document.createElement('div');
    bd.className = 'wk-modal-backdrop open';
    bd.innerHTML = `<div class="wk-modal" role="dialog" aria-modal="true">
      <div class="wk-modal-head"><div class="wk-modal-title">核准裝置 #${did}</div>
        <button class="wk-modal-x" type="button" aria-label="關閉">×</button></div>
      <div class="wk-modal-body" style="display:flex;flex-direction:column;gap:10px;">
        <label><input type="radio" name="ap-mode" value="bind" checked> 綁到現有使用者</label>
        ${bindStoreFilter}
        <select class="wk-select" id="ap-bind">${bindUserOpts(users)}</select>
        <label><input type="radio" name="ap-mode" value="new"> 建新帳號並綁定</label>
        <div class="wk-toolbar-row">
          <input class="wk-input" type="text" id="ap-nu-name" placeholder="姓名" autocomplete="off">
          <input class="wk-input" type="password" id="ap-nu-pw" placeholder="6位密碼" inputmode="numeric" maxlength="6" autocomplete="off">
          ${isSuper ? `<select class="wk-select" id="ap-nu-role">${roleOpts}</select>` : '<input type="hidden" id="ap-nu-role" value="employee">'}
          ${newStoreSel}
          <button class="wk-btn wk-btn-secondary" id="ap-nu-cap" type="button">錄臉</button>
          <span class="ap-face-status" id="ap-nu-cap-status" style="color:#888;">未錄臉（必填）</span>
        </div>
        <video id="ap-nu-video" autoplay playsinline muted class="ap-video" style="display:none;"></video>
        <canvas id="ap-nu-canvas" style="display:none;"></canvas>
      </div>
      <div class="wk-modal-foot">
        <button class="wk-btn wk-btn-secondary" id="ap-cancel" type="button">取消</button>
        <button class="wk-btn wk-btn-primary" id="ap-confirm" type="button">確認核准</button>
      </div></div>`;
    document.body.appendChild(bd);
    const cam = new Camera(bd.querySelector('#ap-nu-video'), bd.querySelector('#ap-nu-canvas'));
    let pendingFace = null;
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    const close = () => { cam.stop(); bd.remove(); document.removeEventListener('keydown', onKey); };
    document.addEventListener('keydown', onKey);
    bd.addEventListener('click', (e) => { if (e.target === bd) close(); });
    bd.querySelector('.wk-modal-x').addEventListener('click', close);
    bd.querySelector('#ap-cancel').addEventListener('click', close);
    const pw = bd.querySelector('#ap-nu-pw');
    pw.addEventListener('input', () => { pw.value = pw.value.replace(/\D/g, '').slice(0, 6); });
    // 建新帳號錄臉（兩段式：開相機→拍攝；影像不落地、擷取後即關）
    const capBtn = bd.querySelector('#ap-nu-cap');
    const capSt = bd.querySelector('#ap-nu-cap-status');
    const vid = bd.querySelector('#ap-nu-video');
    capBtn.addEventListener('click', async () => {
      if (!cam.isRecording) {
        try { await cam.start(); vid.style.display = 'block'; capBtn.textContent = '拍攝';
          capSt.textContent = '對準鏡頭後按「拍攝」'; capSt.style.color = '#888'; }
        catch (e) { capSt.textContent = '無法開啟鏡頭'; capSt.style.color = '#c62828'; }
        return;
      }
      pendingFace = cam.capture();
      cam.stop(); vid.style.display = 'none';
      capBtn.textContent = '重拍'; capSt.textContent = '✓ 已錄臉'; capSt.style.color = '#2e7d32';
    });
    const bindStoreSel = bd.querySelector('#ap-bind-store');
    const bindSel = bd.querySelector('#ap-bind');
    if (bindStoreSel) {
      // 經理：綁定清單依店別過濾（全部店＝全部；選店＝該店；store_id=null 帳號僅全部店出現）
      bindStoreSel.addEventListener('change', () => {
        const sid = bindStoreSel.value;
        const list = sid ? users.filter((u) => String(u.store_id) === sid) : users;
        bindSel.innerHTML = bindUserOpts(list);
      });
    }
    bd.querySelector('#ap-confirm').addEventListener('click', () => confirmApprove(did, bd, close, () => pendingFace));
  }

  async function confirmApprove(did, panel, close, getFace) {
    const mode = panel.querySelector('input[name="ap-mode"]:checked').value;
    const btn = panel.querySelector('#ap-confirm');
    let payload = {};
    if (mode === 'bind') {
      const v = panel.querySelector('#ap-bind').value;
      if (!v) { setMsg('請選擇使用者', false); return; }
      payload = { bound_user_id: parseInt(v, 10) };
    } else if (mode === 'new') {
      const name = panel.querySelector('#ap-nu-name').value.trim();
      const p = panel.querySelector('#ap-nu-pw').value;
      const role = panel.querySelector('#ap-nu-role').value;
      if (!name) { setMsg('請填姓名', false); return; }
      if (!isValidPin(p)) { setMsg('密碼需為 6 位數字', false); return; }
      const face = getFace ? getFace() : null;
      if (!face) { setMsg('請先錄臉才能建立帳號', false); return; }
      const nu = { name, password: p, role, face_image: face };
      if (isSuper) {
        const v = panel.querySelector('#ap-nu-store').value;
        nu.store_id = v ? parseInt(v, 10) : null;   // 不選店 → null
      }
      payload = { new_user: nu };
    }
    if (btn) btn.disabled = true;
    try {
      const { status, data } = await api.approveDevice(did, payload);
      if (status === 200 && data.status === 'ok') { setMsg('已核准（換機會自動撤舊）', true); close(); await loadList(); }
      else if (status === 403) { setMsg('無權限', false); if (btn) btn.disabled = false; }
      else { setMsg('核准失敗（' + (data.message || '') + '）', false); if (btn) btn.disabled = false; }
    } catch (e) { setMsg('核准失敗，請重試', false); if (btn) btn.disabled = false; }
  }

  async function removeDevice(did) {
    if (!confirm('確定刪除此裝置？刪除後該手機需重新註冊並重新核准；若為使用中的已核准裝置，將立即登出。')) return;
    try {
      const { status, data } = await api.deleteDevice(did);
      if (status === 200 && data.status === 'ok') { setMsg('已刪除', true); await loadList(); }
      else if (status === 403) setMsg('無權限', false);
      else setMsg('刪除失敗', false);
    } catch (e) { setMsg('刪除失敗，請重試', false); }
  }

  loadList();
}
