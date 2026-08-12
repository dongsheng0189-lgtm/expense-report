import { CalcEngine } from './calculator.js';
import { convertAll } from './currency.js';
import { loadRates } from './fx.js';
import { canonicalToken, buildSequence, matchesSecret, withinWindow } from './secret.js';
import { setE2ESample } from './camera.js';
import { reportBootTiming } from './boot_timing.js';
import { applyBootConfig } from './boot_config.js';

// per-device 設定不再放在 HTML（那會讓 / 不能安全進 SW 快取），改由開機那一發
// /api/v1/fx 帶回來填進這個物件（見 boot_config.js）。
const cfg = {};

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

const engine = new CalcEngine();
const fxPanel = document.getElementById('fx-panel');
const calcDisplay = document.getElementById('calc-display');

let mode = 'calc';           // 'calc' | 'fx'
let seq = [];                // 暗號 token 累積（自載入/清除起）
let triggerLocked = false;   // 6 秒窗逾時後鎖定
let bootTs = 0;

// 開機那一發：匯率 + per-device 設定，全 App 只打這一次（initFx 也是消費它，不可再打一次，
// 否則開 App 會送出兩個請求）。6 秒暗號窗從「設定到手」起算，不是從頁面載入起算——
// 設定是非同步來的，用載入時間起算會在慢網路下把窗吃掉。
const bootReady = loadRates().then((r) => {
  applyBootConfig(cfg, r.boot);
  bootTs = Date.now();
  if (cfg.e2e) {   // 開發專用：載入樣本收據，讓拍單不需相機即可測 UI 流程
    fetch('/dev/sample-receipt').then((x) => x.json())
      .then((d) => { if (d.image) setE2ESample(d.image); })
      .catch(() => {});
  }
  setTimeout(() => {          // 逾時後把暗號雜湊從記憶體抹掉（行為與原本相同）
    triggerLocked = true;
    cfg.secretHash = null;
    cfg.accountantSecretHash = null;
    cfg.identity = null;
  }, 6000);
  return r;
});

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
  const r = await bootReady;      // 共用開機那一發，不再自己打一次 /api/v1/fx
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
// 吃 cfg 的欄位名而不是值：設定是非同步到手的，先取值會永遠拿到 undefined。
async function checkSecretAgainst(field) {
  await bootReady;              // 設定還沒到就等那一發，不會漏判
  const hash = cfg[field];
  if (!hash) return false;
  if (triggerLocked || mode !== 'calc') return false;
  if (!withinWindow(bootTs, Date.now())) { triggerLocked = true; return false; }
  return matchesSecret(buildSequence(seq), hash);
}
function checkSecret() { return checkSecretAgainst('secretHash'); }
// 會計專屬暗號（0/64=）：與一般暗號並存，比對成功開會計登入變體(PIN+動態碼，無相機)。
function checkAccountantSecret() { return checkSecretAgainst('accountantSecretHash'); }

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

// 報帳層是另一包（線上＝js/report.js，本機＝js/report_entry.js 原始模組），**暗號正確
// 才下載**，而且一律走網路拿最新（見 sw.js 的 network-only）。URL 由伺服器透過 boot 設定
// 給，不是字面量——esbuild 因此不會把報帳層靜態併回 shell 裡。
let reportModule = null;
async function loadReport() {
  if (reportModule) return reportModule;
  await bootReady;
  if (!cfg.reportUrl) throw new Error('no report url');
  reportModule = await import(`/static/${cfg.reportUrl}`);
  return reportModule;
}

// 失敗＝離線或載入不到報帳層。維持計算機的樣子，只給一句像計算機會講的話。
const reportFailMsg = '無法連線，請確認網路後再試';
window.__openAuth = async (seedMode) => {
  try { (await loadReport()).openAuth(seedMode); }
  catch { window.alert(reportFailMsg); }
};
window.__openAuthTotp = async () => {
  try { (await loadReport()).openAuthTotp(); }
  catch { window.alert(reportFailMsg); }
};

// 暗號一律開登入視窗、要求重新認證（PIN＋臉），不因 cfg.identity 已登入就跳過。
// 理由（安全）：登出若沒真的生效（logout POST 失敗、或 SW 回了快取的舊 / 頁面，
// 尤其 worker 被砍/離線時），舊 identity 會殘留；若跳過認證就會直接進舊帳號＝登出無效。
// 一律重新認證則不論 session/快取狀態，進帳號都需 PIN＋臉，安全一致。

initFx();
renderCalc();

// 開機耗時回報：等 load 之後才有 loadEventEnd，再排一個 macrotask 讓該事件先寫完。
window.addEventListener('load', () => { setTimeout(() => reportBootTiming(), 0); });

// 裝置註冊已併進開機那一發 /api/v1/fx（見 app/fx/routes.py）：未解鎖階段不該出現
// register-device 這種「報帳味」的路徑，順帶少一趟往返。
