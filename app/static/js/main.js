import { CalcEngine } from './calculator.js';
import { convertAll } from './currency.js';
import { loadRates } from './fx.js';
import { canonicalToken, buildSequence, matchesSecret, withinWindow } from './secret.js';
import { openAuth, showAppView } from './auth.js';
import { showAdminPanel } from './admin.js';
import { showReconcilePanel } from './reconcile.js';
import { showEmployeeApp } from './employee_app.js';
import { showManagerApp } from './manager_app.js';
import { showSuperApp } from './super_app.js';
import { setE2ESample } from './camera.js';

const cfg = JSON.parse(document.getElementById('app-config').textContent);

// 計算機高度以 visualViewport（真實可視高）鎖定：standalone PWA 在登入(鍵盤)互動後，CSS 視窗
// 單位(vh/dvh/svh)與 fixed 的 layout viewport 會量到比實際可視區大的值，使底部按鍵被裁。
// visualViewport.height 反映當下真正看得見的高度，用它覆寫 #calc-app 高度即可避免裁切。
function lockCalcHeight() {
  const el = document.getElementById('calc-app');
  if (!el) return;
  const vv = window.visualViewport;
  el.style.height = (vv ? vv.height : window.innerHeight) + 'px';
}
lockCalcHeight();
if (window.visualViewport) {
  window.visualViewport.addEventListener('resize', lockCalcHeight);
  window.visualViewport.addEventListener('scroll', lockCalcHeight);
}
window.addEventListener('resize', lockCalcHeight);
window.addEventListener('orientationchange', lockCalcHeight);
window.addEventListener('pageshow', lockCalcHeight);

// 【暫時診斷】standalone PWA 底部被裁：偵測到內容超出可視（末鍵 bottom > innerHeight）時
// 自動顯示紅條，撈真實視窗量測；?diag=1 可強制顯示、?diag=0 關閉。定位根因後移除。
// 自動顯示是因 Android PWA 不與瀏覽器共用 localStorage，旗標帶不進 app。
{
  let _force = false;
  try {
    const _q = new URLSearchParams(location.search).get('diag');
    if (_q === '1') localStorage.setItem('calcDiag', '1');
    if (_q === '0') localStorage.removeItem('calcDiag');
    _force = localStorage.getItem('calcDiag') === '1';
  } catch (e) { /* ignore */ }
  const _box = document.createElement('div');
  _box.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:99999;background:rgba(200,0,0,.9);color:#fff;font:11px/1.3 monospace;padding:4px 6px;white-space:pre;pointer-events:none;display:none';
  document.body.appendChild(_box);
  const _diag = () => {
    const vv = window.visualViewport || {};
    const app = document.getElementById('calc-app');
    const keys = document.querySelector('.keys');
    const lk = keys && keys.lastElementChild;
    const ar = app ? app.getBoundingClientRect() : {};
    const lr = lk ? lk.getBoundingClientRect() : {};
    const cut = Math.round(lr.bottom || 0) > window.innerHeight + 1;
    _box.style.display = (_force || cut) ? 'block' : 'none';
    _box.textContent =
      'innerH=' + window.innerHeight + ' docCH=' + document.documentElement.clientHeight +
      ' scrH=' + screen.height + ' dpr=' + window.devicePixelRatio + '\n' +
      'vvH=' + Math.round(vv.height || 0) + ' vvTop=' + Math.round(vv.offsetTop || 0) +
      ' vvScale=' + (vv.scale || 0) + '\n' +
      'appH=' + Math.round(ar.height || 0) + ' appBot=' + Math.round(ar.bottom || 0) +
      ' keyBot=' + Math.round(lr.bottom || 0) + ' CUT=' + cut;
  };
  _diag();
  setInterval(_diag, 500);
  if (window.visualViewport) window.visualViewport.addEventListener('resize', _diag);
}

// 開發專用：E2E 模式載入樣本收據，讓拍單不需相機即可測 UI 流程。
if (cfg.e2e) {
  fetch('/dev/sample-receipt')
    .then((r) => r.json())
    .then((d) => { if (d.image) setE2ESample(d.image); })
    .catch(() => {});
}
const engine = new CalcEngine();
const fxPanel = document.getElementById('fx-panel');
const calcDisplay = document.getElementById('calc-display');

let mode = 'calc';           // 'calc' | 'fx'
let seq = [];                // 暗號 token 累積（自載入/清除起）
let triggerLocked = false;   // 6 秒窗逾時後鎖定
const loadTs = Date.now();
setTimeout(() => {
  triggerLocked = true;
  cfg.secretHash = null;
  cfg.identity = null;
  const acEl = document.getElementById('app-config');
  if (acEl) acEl.textContent = '{}';
}, 6000);

// ---- 顯示 ----
function renderCalc() { calcDisplay.textContent = engine.display; }

// ---- 匯率 ----
let fxState = { ok: false, currencies: [], rates: {}, from: 'TWD', amount: '0' };

function renderFx() {
  const chips = document.getElementById('fx-currencies');
  const amountEl = document.getElementById('fx-amount');
  const results = document.getElementById('fx-results');
  const updated = document.getElementById('fx-updated');

  chips.innerHTML = '';
  fxState.currencies.forEach((c) => {
    const b = document.createElement('button');
    b.className = 'fx-chip' + (c === fxState.from ? ' active' : '');
    b.textContent = c;
    b.type = 'button';
    b.addEventListener('click', () => { fxState.from = c; renderFx(); });
    chips.appendChild(b);
  });

  amountEl.textContent = fxState.amount;

  if (!fxState.ok) {
    results.innerHTML = '<div class="fx-unavailable">暫時無法取得匯率</div>';
    updated.textContent = '';
    return;
  }
  const out = convertAll(parseFloat(fxState.amount) || 0, fxState.from,
    fxState.currencies, fxState.rates);
  results.innerHTML = '';
  Object.keys(out).forEach((c) => {
    const row = document.createElement('div');
    row.className = 'fx-row';
    row.innerHTML = `<span>${c}</span><span>${out[c].toLocaleString('en-US', { maximumFractionDigits: 2 })}</span>`;
    results.appendChild(row);
  });
  updated.textContent = fxState.fetchedAt
    ? '更新：' + new Date(fxState.fetchedAt).toLocaleString('zh-TW', { timeZone: 'Asia/Taipei' })
    : '';
}

async function initFx() {
  const r = await loadRates();
  fxState.ok = r.ok;
  fxState.currencies = r.currencies || [];
  fxState.rates = r.rates || {};
  if (fxState.currencies.length && !fxState.currencies.includes(fxState.from)) {
    fxState.from = fxState.currencies[0];
  }
  fxState.fetchedAt = r.fetchedAt;
  if (mode === 'fx') renderFx();
}

// ---- tab 切換 ----
document.querySelectorAll('.tab').forEach((t) => {
  t.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach((x) => x.classList.remove('active'));
    t.classList.add('active');
    mode = t.dataset.tab;
    if (mode === 'fx') {
      calcDisplay.hidden = true; fxPanel.hidden = false; renderFx();
    } else {
      calcDisplay.hidden = false; fxPanel.hidden = true; renderCalc();
    }
  });
});

// ---- fx 金額輸入 ----
function fxDigit(d) {
  if (fxState.amount === '0') fxState.amount = d;
  else fxState.amount += d;
  renderFx();
}
function fxDot() { if (!fxState.amount.includes('.')) fxState.amount += '.'; renderFx(); }
function fxClear() { fxState.amount = '0'; renderFx(); }

// ---- 暗號偵測（僅 calc mode）----
async function checkSecret() {
  if (!cfg.secretHash) return false;
  if (triggerLocked || mode !== 'calc') return false;
  if (!withinWindow(loadTs, Date.now())) { triggerLocked = true; return false; }
  const ok = await matchesSecret(buildSequence(seq), cfg.secretHash);
  return ok;
}

// ---- 鍵盤事件 ----
document.querySelector('.keys').addEventListener('click', async (e) => {
  const btn = e.target.closest('button');
  if (!btn) return;

  const digit = btn.dataset.digit;
  const op = btn.dataset.op;
  const action = btn.dataset.action;

  if (mode === 'fx') {
    if (digit !== undefined) fxDigit(digit);
    else if (action === 'dot') fxDot();
    else if (action === 'clear') fxClear();
    // 匯率 tab 忽略運算子與 =
    return;
  }

  // calc mode：同時餵計算機引擎與暗號序列
  if (digit !== undefined) { seq.push(digit); engine.inputDigit(digit); renderCalc(); }
  else if (op !== undefined) { seq.push(canonicalToken(btn.textContent)); engine.inputOp(op); renderCalc(); }
  else if (action === 'dot') { seq.push('.'); engine.inputDot(); renderCalc(); }
  else if (action === 'negate') { engine.negate(); renderCalc(); }
  else if (action === 'percent') { engine.percent(); renderCalc(); }
  else if (action === 'clear') { seq = []; engine.clear(); renderCalc(); }
  else if (action === 'equals') {
    if (await checkSecret()) {
      seq = []; engine.clear(); renderCalc();
      window.__openAuth(cfg.seedMode);   // Task 11 換成真流程
      return;
    }
    seq = []; engine.equals(); renderCalc();
  }
});

window.__openAuth = openAuth;

// 若伺服器判定本 session 已登入 → 暗號直接回登入後畫面（不需重打密碼）
// （由 Task 11：登入後畫面）。這裡僅在暗號觸發時判斷，故保留 identity 供 openAuth 分流。
if (cfg.identity) {
  const orig = window.__openAuth;
  window.__openAuth = function (seedMode) {
    if (cfg.identity) {
      if (cfg.identity.role === 'accountant') {
        showReconcilePanel(cfg.identity);
      } else if (cfg.identity.role === 'super_admin') {
        if (window.matchMedia('(pointer: coarse)').matches) showSuperApp(cfg.identity);
        else showAdminPanel(cfg.identity);
      } else if (cfg.identity.role === 'manager') {
        showManagerApp(cfg.identity);
      } else if (cfg.identity.role === 'employee') {
        showEmployeeApp(cfg.identity);
      } else {
        showAppView(cfg.identity);
      }
      return;
    }
    orig(seedMode);
  };
}

initFx();
renderCalc();

// 開頁即註冊裝置：未知裝置進待核准佇列（已核准者更新 last_seen；cookie 去重）
(async () => {
  try {
    await fetch('/api/v1/register-device', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ device_name: navigator.userAgent.slice(0, 100) }),
    });
  } catch (e) { /* best-effort：網路故障不影響計算機幌子 */ }
})();
