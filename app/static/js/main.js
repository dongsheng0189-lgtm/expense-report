import { CalcEngine } from './calculator.js';
import { convertAll } from './currency.js';
import { loadRates } from './fx.js';
import { canonicalToken, buildSequence, matchesSecret, withinWindow } from './secret.js';
import { openAuth, openAuthTotp, showAppView } from './auth.js';
import { showAdminPanel } from './admin.js';
import { showReconcilePanel } from './reconcile.js';
import { showEmployeeApp } from './employee_app.js';
import { showManagerApp } from './manager_app.js';
import { showSuperApp } from './super_app.js';
import { setE2ESample } from './camera.js';
import { reportBootTiming } from './boot_timing.js';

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
  cfg.accountantSecretHash = null;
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
async function checkSecretAgainst(hash) {
  if (!hash) return false;
  if (triggerLocked || mode !== 'calc') return false;
  if (!withinWindow(loadTs, Date.now())) { triggerLocked = true; return false; }
  return matchesSecret(buildSequence(seq), hash);
}
function checkSecret() { return checkSecretAgainst(cfg.secretHash); }
// 會計專屬暗號（0/64=）：與一般暗號並存，比對成功開會計登入變體(PIN+動態碼，無相機)。
function checkAccountantSecret() { return checkSecretAgainst(cfg.accountantSecretHash); }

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
    if (await checkAccountantSecret()) {
      seq = []; engine.clear(); renderCalc();
      window.__openAuthTotp();
      return;
    }
    seq = []; engine.equals(); renderCalc();
  }
});

window.__openAuth = openAuth;
window.__openAuthTotp = openAuthTotp;

// 暗號一律開登入視窗、要求重新認證（PIN＋臉），不因 cfg.identity 已登入就跳過。
// 理由（安全）：登出若沒真的生效（logout POST 失敗、或 SW 回了快取的舊 / 頁面，
// 尤其 worker 被砍/離線時），舊 identity 會殘留；若跳過認證就會直接進舊帳號＝登出無效。
// 一律重新認證則不論 session/快取狀態，進帳號都需 PIN＋臉，安全一致。

initFx();
renderCalc();

// 開機耗時回報：等 load 之後才有 loadEventEnd，再排一個 macrotask 讓該事件先寫完。
window.addEventListener('load', () => { setTimeout(() => reportBootTiming(), 0); });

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
