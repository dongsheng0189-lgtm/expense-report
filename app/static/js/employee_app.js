// 員工手機殼（UI 重塑 2026-07）：抬頭 + 3 pane 內容區 + 底部 tab bar。
// 取代員工登入後原本逐頁 .modal-box 疊層流程（auth.js showAppView，非員工 fallback 仍保留）。
// pane 內容：拍單（Task 2 capture.js renderShootPane）、確認區（Task 3 pending.js renderConfirmPane）
// 全部 3 pane 已接上（拍單/確認區/複查）。
import { escapeHtml, isValidPin } from './admin_util.js';
import { renderShootPane } from './capture.js';
import { renderConfirmPane } from './pending.js';
import { renderReviewPane } from './review.js';
import { mbToast, stopPaneCamera, postJSON, wireFontScale } from './mb_util.js';
export { mbToast, stopPaneCamera };   // 保留對外名稱：capture.js/pending.js 仍 `import { mbToast } from './employee_app.js'`

const root = () => document.getElementById('modal-root');

export function showEmployeeApp(identity) {
  const store = identity.store_code || ''; // identity 現無 store_code，店徽不顯示（不造假、不動後端）
  root().innerHTML = `
    <div class="mb-app" id="mb-app">
      <header class="mb-appbar">
        <div class="mb-who">
          ${store ? `<span class="mb-store-badge">${escapeHtml(store)}</span>` : ''}
          <span><span class="mb-name">${escapeHtml(identity.name)}</span><span class="mb-sub">員工</span></span>
        </div>
        <!-- 橫式拍攝選項暫停用（2026-07-31）：iOS 上「選橫式＋把手機實體轉橫」＝雙重旋轉，
             導致快門收不到點擊；直式拍照正常。功能與 .mb-app.land 橫式 CSS 全部保留。
             恢復方式＝移除本註解外框 + 取消下方「直橫切換」接線的註解。
        <div class="mb-orient" role="group" aria-label="拍攝方向">
          <button type="button" id="mb-opt-portrait" aria-pressed="true">直式</button>
          <button type="button" id="mb-opt-landscape" aria-pressed="false">橫式</button>
        </div>
        -->
        <div class="mb-appbar-actions">
          <button class="mb-icon-btn mb-fs-btn" id="mb-fontsize" title="字級大小" aria-label="字級大小">字</button>
          <button class="mb-icon-btn" id="mb-mypw" title="修改密碼" aria-label="修改密碼">🔑</button>
          <button class="mb-icon-btn" id="mb-logout" title="登出" aria-label="登出">⎋</button>
        </div>
      </header>
      <main class="mb-content">
        <section class="mb-pane active" id="mb-pane-shoot" aria-label="拍單"></section>
        <section class="mb-pane" id="mb-pane-confirm" aria-label="確認區"></section>
        <section class="mb-pane" id="mb-pane-review" aria-label="複查"></section>
      </main>
      <nav class="mb-tabbar" aria-label="主功能">
        <button class="mb-tab active" data-tab="shoot" type="button">拍單</button>
        <button class="mb-tab" data-tab="confirm" type="button">確認區<span class="mb-badge zero" id="mb-confirm-badge">0</span></button>
        <button class="mb-tab" data-tab="review" type="button">複查</button>
      </nav>
      <div class="mb-toast" id="mb-toast" role="status" aria-live="polite"></div>
    </div>`;

  const panes = {
    shoot: document.getElementById('mb-pane-shoot'),
    confirm: document.getElementById('mb-pane-confirm'),
    review: document.getElementById('mb-pane-review'),
  };
  let activeTab = 'shoot';

  function showTab(name) {
    if (!panes[name] || name === activeTab) return;
    // 切走目前 pane 前先停該 pane 內的相機串流（Task 2 拍單 pane 會有 live getUserMedia）。
    stopPaneCamera(panes[activeTab]);
    activeTab = name;
    document.querySelectorAll('.mb-tab').forEach((t) => t.classList.toggle('active', t.dataset.tab === name));
    Object.entries(panes).forEach(([k, el]) => el.classList.toggle('active', k === name));
    renderPane(name);
  }

  function renderPane(name) {
    if (name === 'shoot') {
      renderShootPane(panes.shoot, { onUploaded: () => { showTab('confirm'); } });
    } else if (name === 'confirm') {
      renderConfirmPane(panes.confirm, { onCountChange: setConfirmBadge });
    } else if (name === 'review') {
      renderReviewPane(panes.review);
    }
  }

  // 供 Task 3 renderConfirmPane 的 onCountChange 回呼沿用；Task 1 先定義、殼本身不驅動內容。
  function setConfirmBadge(n) {
    const b = document.getElementById('mb-confirm-badge');
    if (!b) return;
    b.textContent = String(n);
    b.classList.toggle('zero', !n);
  }

  document.querySelectorAll('.mb-tab').forEach((t) => t.addEventListener('click', () => showTab(t.dataset.tab)));

  // 直橫切換暫停用（2026-07-31）：橫式 UI 已隱藏（見上方 header 註解）；功能與 .mb-app.land CSS 保留。
  // 恢復方式＝取消下列註解 + 恢復 header 的 .mb-orient 按鈕。
  /*
  const setLand = (land) => {
    document.getElementById('mb-app').classList.toggle('land', land);
    document.getElementById('mb-opt-portrait').setAttribute('aria-pressed', String(!land));
    document.getElementById('mb-opt-landscape').setAttribute('aria-pressed', String(land));
  };
  document.getElementById('mb-opt-portrait').addEventListener('click', () => setLand(false));
  document.getElementById('mb-opt-landscape').addEventListener('click', () => setLand(true));
  */

  // 登出
  document.getElementById('mb-logout').addEventListener('click', async () => {
    stopPaneCamera(panes[activeTab]);
    await postJSON('/auth/logout');
    location.reload();
  });

  // 員工只能改自己密碼（不再自助更新人臉——臉由主管/經理在帳號頁重錄）
  wireMyPassword();
  wireFontScale();

  renderPane('shoot'); // 進站預設拍單（pane 已是 active，這裡只補呼叫慣例）
}

function wireMyPassword() {
  const btn = document.getElementById('mb-mypw');
  if (!btn) return;
  btn.addEventListener('click', () => {
    const bd = document.createElement('div');
    bd.className = 'wk-modal-backdrop open';
    bd.innerHTML = `<div class="wk-modal" role="dialog" aria-modal="true">
      <div class="wk-modal-head"><div class="wk-modal-title">修改密碼</div>
        <button class="wk-modal-x" type="button" aria-label="關閉">×</button></div>
      <div class="wk-modal-body" style="display:flex;flex-direction:column;gap:10px;">
        <input class="wk-input" type="password" id="mp-old" inputmode="numeric" maxlength="6" placeholder="舊密碼" autocomplete="current-password">
        <input class="wk-input" type="password" id="mp-new" inputmode="numeric" maxlength="6" placeholder="新密碼（6 位數字）" autocomplete="new-password">
        <input class="wk-input" type="password" id="mp-new2" inputmode="numeric" maxlength="6" placeholder="確認新密碼" autocomplete="new-password">
        <div class="wk-msg" id="mp-err" style="min-height:1.2em;color:#c62828"></div>
      </div>
      <div class="wk-modal-foot">
        <button class="wk-btn wk-btn-secondary" id="mp-cancel" type="button">取消</button>
        <button class="wk-btn wk-btn-primary" id="mp-submit" type="button">更新密碼</button>
      </div></div>`;
    document.body.appendChild(bd);
    const close = () => bd.remove();
    const err = bd.querySelector('#mp-err');
    bd.querySelector('.wk-modal-x').addEventListener('click', close);
    bd.querySelector('#mp-cancel').addEventListener('click', close);
    bd.addEventListener('click', (e) => { if (e.target === bd) close(); });
    ['mp-old', 'mp-new', 'mp-new2'].forEach((id) => {
      const el = bd.querySelector('#' + id);
      el.addEventListener('input', () => { el.value = el.value.replace(/\D/g, '').slice(0, 6); });
    });
    bd.querySelector('#mp-submit').addEventListener('click', async () => {
      err.textContent = '';
      const oldp = bd.querySelector('#mp-old').value;
      const np = bd.querySelector('#mp-new').value;
      const np2 = bd.querySelector('#mp-new2').value;
      if (!isValidPin(np)) { err.textContent = '新密碼需為 6 位數字'; return; }
      if (np !== np2) { err.textContent = '兩次新密碼不一致'; return; }
      try {
        const { status } = await postJSON('/admin/me/password', { old_password: oldp, new_password: np });
        if (status === 200) { mbToast('密碼已更新'); close(); }
        else err.textContent = '更新失敗（舊密碼可能不正確）';
      } catch (e) { err.textContent = '更新失敗，請重試'; }
    });
  });
}
