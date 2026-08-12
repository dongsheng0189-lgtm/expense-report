// 客端閒置黑幕保護（登入後啟動）。
// - 閒置 5 分鐘 → 蓋全螢幕不透明黑幕（遮住所有資料）。
// - App 切到背景/鎖螢幕（visibilitychange=hidden）→ 立即蓋黑（連 App 切換器縮圖也是黑的）。
// - **回到前景（visibilitychange=visible）→ 自動判斷，不必等使用者點黑幕**：
//   離開時間已超過 session 時效 → 直接導回計算機（`/`），**連問都不問**（最常見的路徑零請求）；
//   還在時效內 → 問一次 `GET /auth/session`：200 清黑幕續用；否則導回計算機。
//   （點黑幕仍會觸發同一段邏輯，當作 visibilitychange 沒發生時的後備。）
// - 閒置滿 session 時間（會計 30 分、其他 15 分）→ 本機計時器自動導回計算機。
// 不輪詢：只在「回前景且仍在時效內」時 ping 一次 server；其餘全靠本機計時器/事件。
// server 的閒置閘（app/auth/gates.py::_idle_gate）才是 session 是否有效的權威，故用 ping 判定。
//
// **為什麼過期是整頁重導而不是原地切回計算機**：全庫每一條回計算機的路徑都是整頁重載，
// 「看到計算機就一定沒有殘留」這個保證是瀏覽器給的，不是清理程式碼給的（模組層狀態、
// 掛在 body 的浮層、相機串流都不會自己消失）。速度改由 SW 快取解決，不動這個保證。

const BLANK_AFTER_MS = 5 * 60 * 1000;              // 閒置 5 分鐘蓋黑幕
const SESSION_MS_BY_ROLE = { accountant: 30 * 60 * 1000 };
const DEFAULT_SESSION_MS = 15 * 60 * 1000;         // 一般角色 15 分
const ACTIVITY_EVENTS = ['pointerdown', 'keydown', 'touchstart', 'mousemove', 'scroll', 'wheel', 'click'];

let _started = false;
let _sessionMs = DEFAULT_SESSION_MS;
let _role = null;
let _blankTimer = null;
let _logoutTimer = null;
let _lastReset = 0;
let _lastActiveAt = 0;  // 最後一次「真正活動」的時刻（活動事件／點黑幕恢復／剛啟動）。
                        // 閒置時間一律從這裡算——不能用「最後一次進背景」，因為使用者中途
                        // 喚醒手機看一眼（沒點黑幕又鎖回去）會把那個時刻洗掉，計時等於重來，
                        // 明明離開一小時卻被判成「還在時效內」（2026-08-12 真機踩到）。
                        // 伺服器端的閒置閘也是從最後一次請求算，基準一致。

function _isBlanked() { return !!document.getElementById('idle-blank'); }

function _showBlank() {
  if (_isBlanked()) return;
  const ov = document.createElement('div');
  ov.id = 'idle-blank';
  ov.setAttribute('aria-hidden', 'true');
  ov.style.cssText = 'position:fixed;inset:0;z-index:2147483647;background:#000;touch-action:none;';
  ov.addEventListener('pointerdown', (e) => { e.preventDefault(); e.stopPropagation(); _tryResume(); }, { once: true });
  document.body.appendChild(ov);
}

function _removeBlank() {
  const el = document.getElementById('idle-blank');
  if (el) el.remove();
}

function _rearmBlankTap() {
  const ov = document.getElementById('idle-blank');
  if (ov) ov.addEventListener('pointerdown', (e) => { e.preventDefault(); _tryResume(); }, { once: true });
}

// 回前景時「離開了多久」是唯一可信的依據：背景分頁的計時器會被系統節流，
// 不能假設 _logoutTimer 準時觸發。負值（使用者調過時鐘）保守當成過期。
export function shouldForceReload(hiddenMs, role) {
  if (!(hiddenMs >= 0)) return true;
  return hiddenMs >= sessionMsForRole(role);
}

// 回傳 'reload'（已導向 /）、'resume'（session 還在，可續用）或 'retry'（網路失敗，留黑幕）。
// deps 讓測試注入假的 fetch/location；正式呼叫端傳真的。
export async function resumeOrReload(hiddenMs, role, deps) {
  const { fetch: fetchFn, location: loc } = deps;
  if (shouldForceReload(hiddenMs, role)) {
    loc.href = '/';               // 必然過期：連問都不必問，這是最常見的路徑
    return 'reload';
  }
  let ok = false;
  try {
    const res = await fetchFn('/auth/session', { headers: { Accept: 'application/json' } });
    const data = await res.json().catch(() => ({}));
    ok = res.status === 200 && data.status === 'ok';
  } catch {
    return 'retry';               // 網路失敗：不誤放行、也不強制登出
  }
  if (ok) return 'resume';
  loc.href = '/';
  return 'reload';
}

// 回到前景時**自動**能做的事，只有一件：已經必然過期就直接回計算機（零請求、瞬間）。
// **session 還在時什麼都不做，黑幕留著等使用者主動點** —— 那一點就是把關本身：
// 鎖屏/切背景後再打開，畫面必須是黑的，不能自動掀開露出資料
// （2026-08-12 我一度把這條也改成自動恢復，使用者按 power 再開就直接看到主管畫面，
//  是安全性退化，已改回）。
export function visibleAction(idleMs, role) {
  return shouldForceReload(idleMs, role) ? 'reload' : 'stay-blanked';
}

// 回到前景要做什麼。抽成純函式讓「規則」可測（測試鎖住三種結果與時效邊界）。
// ⚠️ **接線本身測不到**：下面 _handleVisible 傳進來的是不是 _lastActiveAt，沒有 DOM 測試
// 環境就驗不了（實測把它換成別的變數，全套測試照樣綠）。所以這裡寫清楚：
// **一定要傳 lastActiveAt（最後一次真正活動）**，不能傳「最後一次進背景」的時刻——使用者
// 中途喚醒手機看一眼（沒點黑幕又鎖回去）會把後者洗掉，離開一小時也會被判成還在時效內
// （2026-08-12 真機踩到）。這條只能靠真機驗：離開超過 15 分鐘回來要直接看到計算機。
export function decideOnVisible({ blanked, lastActiveAt, now, role }) {
  if (!blanked) return 'noop';
  return visibleAction(lastActiveAt ? now - lastActiveAt : 0, role);
}

function _idleMs() {
  return _lastActiveAt ? Date.now() - _lastActiveAt : 0;
}

function _handleVisible() {
  const action = decideOnVisible({
    blanked: _isBlanked(), lastActiveAt: _lastActiveAt, now: Date.now(), role: _role,
  });
  if (action === 'reload') window.location.href = '/';
  // 'stay-blanked'：黑幕原封不動，等使用者點（_tryResume）才問 server
}

// 點黑幕（使用者主動恢復）：問 server session 還在不在，在就掀開黑幕續用。
async function _tryResume() {
  const r = await resumeOrReload(_idleMs(), _role, {
    fetch: (...a) => window.fetch(...a),
    location: window.location,
  });
  if (r === 'resume') {
    _removeBlank();
    _resetIdle();                 // 這裡會把 _lastActiveAt 推到現在
  } else if (r === 'retry') {
    _rearmBlankTap();             // 網路失敗：留黑幕、可再點重試（不誤放行）
  }
}

function _logout() {
  window.location.href = '/';     // 頁面 reload 自然停掉 watcher
}

function _resetIdle() {
  _lastActiveAt = Date.now();
  if (_blankTimer) clearTimeout(_blankTimer);
  if (_logoutTimer) clearTimeout(_logoutTimer);
  _blankTimer = setTimeout(_showBlank, BLANK_AFTER_MS);
  _logoutTimer = setTimeout(_logout, _sessionMs);
}

function _onActivity() {
  if (_isBlanked()) return;       // 已蓋黑：一般活動不解除（要點黑幕走 _tryResume）
  const now = Date.now();
  if (now - _lastReset < 1000) return;   // 節流：最多每秒重置一次（避免 mousemove 狂重設）
  _lastReset = now;
  _resetIdle();
}

function _onVisibility() {
  if (document.visibilityState === 'hidden') {
    _showBlank();                 // 切背景/鎖屏立即蓋黑（不碰 _lastActiveAt：進背景不是活動）
  } else {
    _handleVisible();             // 回前景自動判斷，不必等使用者點黑幕
  }
}

// 測試/純邏輯用：依角色回 session 毫秒。
export function sessionMsForRole(role) {
  return SESSION_MS_BY_ROLE[role] || DEFAULT_SESSION_MS;
}

export function startIdleScreen(identity) {
  if (_started) return;
  _started = true;
  _role = (identity && identity.role) || null;
  _sessionMs = sessionMsForRole(_role);
  ACTIVITY_EVENTS.forEach((ev) => window.addEventListener(ev, _onActivity, { passive: true }));
  document.addEventListener('visibilitychange', _onVisibility);
  _resetIdle();
}
