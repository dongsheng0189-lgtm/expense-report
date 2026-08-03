// 客端閒置黑幕保護（登入後啟動）。
// - 閒置 5 分鐘 → 蓋全螢幕不透明黑幕（遮住所有資料）。
// - App 切到背景/鎖螢幕（visibilitychange=hidden）→ 立即蓋黑（連 App 切換器縮圖也是黑的）。
// - 點黑幕（回來）→ 問 server `GET /auth/session`：session 還在(200)→清黑幕續用（同時續期）；
//   已過/未登入(401)→ 導回計算機（/）。
// - 閒置滿 session 時間（會計 30 分、其他 15 分）→ 本機計時器自動導回計算機。
// 不輪詢：只在「點黑幕」互動時 ping 一次 server；其餘全靠本機計時器/事件。
// server 的閒置閘（app/auth/gates.py::_idle_gate）才是 session 是否有效的權威，故用 ping 判定。

const BLANK_AFTER_MS = 5 * 60 * 1000;              // 閒置 5 分鐘蓋黑幕
const SESSION_MS_BY_ROLE = { accountant: 30 * 60 * 1000 };
const DEFAULT_SESSION_MS = 15 * 60 * 1000;         // 一般角色 15 分
const ACTIVITY_EVENTS = ['pointerdown', 'keydown', 'touchstart', 'mousemove', 'scroll', 'wheel', 'click'];

let _started = false;
let _sessionMs = DEFAULT_SESSION_MS;
let _blankTimer = null;
let _logoutTimer = null;
let _lastReset = 0;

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

// 點黑幕：問 server session 是否還在。在→續用；過期/未登入→回計算機；網路失敗→留黑幕可重點。
async function _tryResume() {
  try {
    const res = await fetch('/auth/session', { headers: { Accept: 'application/json' } });
    const data = await res.json().catch(() => ({}));
    if (res.status === 200 && data.status === 'ok') {
      _removeBlank();
      _resetIdle();               // 續用，重新計時
      return;
    }
  } catch {
    _rearmBlankTap();             // 網路失敗：保守留黑幕、可再點重試（不誤放行）
    return;
  }
  window.location.href = '/';     // session 過期/未登入 → 回計算機
}

function _logout() {
  window.location.href = '/';     // 頁面 reload 自然停掉 watcher
}

function _resetIdle() {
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
  if (document.visibilityState === 'hidden') _showBlank();   // 切背景/鎖屏立即蓋黑
}

// 測試/純邏輯用：依角色回 session 毫秒。
export function sessionMsForRole(role) {
  return SESSION_MS_BY_ROLE[role] || DEFAULT_SESSION_MS;
}

export function startIdleScreen(identity) {
  if (_started) return;
  _started = true;
  _sessionMs = sessionMsForRole(identity && identity.role);
  ACTIVITY_EVENTS.forEach((ev) => window.addEventListener(ev, _onActivity, { passive: true }));
  document.addEventListener('visibilitychange', _onVisibility);
  _resetIdle();
}
