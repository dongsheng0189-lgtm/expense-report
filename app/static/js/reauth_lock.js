// 短閒置鎖（Phase 2 P2-b）。任一 API 回 { status: 'reauth_required' }（HTTP 401）時，
// 全螢幕跳 PIN 鎖畫面，重新輸入 PIN 解鎖（不登出、不用臉、不清 session）。
// 沿用 auth.js 既有的 .modal-backdrop 樣式；比照 location_block.js 的 shown/isXxx/showXxx/reportIfXxx 結構。
let _showing = false;

export function isReauthRequired(status, data) {
  return status === 401 && !!data && data.status === 'reauth_required';
}

function _removeOverlay() {
  const el = document.getElementById('reauth-overlay');
  if (el) el.remove();
  _showing = false;
}

export function showReauthLock() {
  if (_showing) return;
  _showing = true;
  const ov = document.createElement('div');
  ov.id = 'reauth-overlay';
  ov.className = 'modal-backdrop';  // 沿用既有全屏遮罩 class（與 location_block 同）
  ov.innerHTML = `
    <div class="reauth-box">
      <div class="reauth-title">請重新輸入 PIN 解鎖</div>
      <div class="reauth-row">
        <input id="reauth-pin" type="password" inputmode="numeric" maxlength="6"
               autocomplete="off" class="reauth-input" />
        <button id="reauth-go" type="button" class="wk-btn wk-btn-primary reauth-go">解鎖</button>
      </div>
      <div id="reauth-msg" class="reauth-msg"></div>
    </div>`;
  document.body.appendChild(ov);
  const input = ov.querySelector('#reauth-pin');
  const msg = ov.querySelector('#reauth-msg');
  input.focus();
  input.addEventListener('input', () => { input.value = input.value.replace(/\D/g, '').slice(0, 6); });

  async function submit() {
    const pin = (input.value || '').replace(/\D/g, '').slice(0, 6);
    if (pin.length !== 6) { msg.textContent = '請輸入 6 位 PIN'; return; }
    let resp;
    try {
      resp = await fetch('/auth/reverify', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: pin }),
      });
    } catch (_e) { msg.textContent = '網路錯誤，請重試'; return; }
    const data = await resp.json().catch(() => ({}));
    if (resp.status === 200 && data.status === 'ok') {
      _removeOverlay();
      location.reload();  // 解鎖後重載當前畫面，確保資料是解鎖後取得
    } else if (data.status === 'wrong_password') {
      msg.textContent = 'PIN 錯誤'; input.value = ''; input.focus();
    } else if (resp.status === 429) {
      msg.textContent = '嘗試過多，請 30 分鐘後再試';
    } else {  // not_logged_in 或其他 → 回完整登入
      window.location.href = '/';
    }
  }
  ov.querySelector('#reauth-go').addEventListener('click', submit);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') submit(); });
}

// 供各 api wrapper 呼叫：偵測到 reauth_required 就觸發 PIN 鎖（副作用），不影響原本 {status,data} 回傳值。
export function reportIfReauthRequired(status, data) {
  if (isReauthRequired(status, data)) showReauthLock();
}
