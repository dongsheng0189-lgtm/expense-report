# Phase 2 重開 app 重驗 PIN（二階段閒置鎖）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 閒置超過短門檻（預設 5 分）即鎖，需重驗 PIN（不用臉、不登出）才解鎖；閒置超過 30 分仍完全登出。收掉遺失手機的 session 殘留窗。

**Architecture:** `_idle_gate`（before_request）改二階段：短閒置→`reauth_required`（不清 session）、長閒置→`session_expired`（清）。新 `POST /auth/reverify`（PIN-only 同 session 使用者解鎖、錯誤記入 P2-b① 鎖定）。前端全域處理 `reauth_required` → 全屏 PIN 鎖畫面 → `/auth/reverify` 解鎖。

**Tech Stack:** Flask、pytest（後端）；原生 ES module、node --test（前端純邏輯）。無新第三方套件。

## Global Constraints
- **後端強制**：鎖定在 `_idle_gate`；前端繞過也擋得住。
- 重驗只收 **PIN**、同一 session 使用者、**不清 session**、**不發新 session**；錯誤 PIN 記入既有登入鎖定（`app/security/lockout.py`）。
- 不改「閒置 30 分完全登出」外層；本功能在其內加「短閒置→鎖」。
- 鎖定時 `_idle_gate` **不滑動** `_last_request_at`、**不清 session**。
- `REAUTH_LOCK_SECONDS < IDLE_MAX_SECONDS(1800)`。時間 UTC。回應 `jsonify(status=..., message=...)`。
- 每 task 結尾 `.venv/bin/python -m pytest -q` 全綠（基準 620，只增不減）。

## File Structure
| 檔案 | 動作 | 責任 |
|---|---|---|
| `app/config.py` | Modify | 加 `REAUTH_LOCK_SECONDS`。 |
| `app/auth/gates.py` | Modify | `_idle_gate` 二階段 + reverify 路徑早退。 |
| `app/auth/routes.py` | Modify | `POST /auth/reverify`。 |
| `tests/test_reauth_lock.py` | Create | 閘二階段 + reverify TDD。 |
| `app/static/js/reauth_lock.js` | Create | `reportIfReauthRequired` + PIN 鎖畫面。 |
| `app/static/js/admin_api.js`、`expenses_api.js`、`mb_util.js` | Modify | 掛 `reportIfReauthRequired`。 |

**Interfaces**：`POST /auth/reverify`→`{status:"ok"|"wrong_password"|"not_logged_in"|"too_many_attempts"}`；gate 回 `{status:"reauth_required"}`(401)。

---

## Task 1: config + 二階段閒置閘 + `/auth/reverify` 端點

**Files:** Modify `app/config.py`、`app/auth/gates.py`、`app/auth/routes.py`；Create `tests/test_reauth_lock.py`

**Interfaces:** Consumes `session`、`attempt_key`/`check_locked`/`record_failure`/`clear_attempts`（已 import 於 auth/routes.py）、`User`。Produces `/auth/reverify`、gate `reauth_required`。

- [ ] **Step 1: 寫失敗測試**

`tests/test_reauth_lock.py`：
```python
import time
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models.user import User
from app.models.store import Store
from app.models.device import Device


class _Cfg(TestConfig):
    REAUTH_LOCK_SECONDS = 300


@pytest.fixture
def app():
    app = create_app(_Cfg)
    with app.app_context():
        db.create_all()
        st = Store(name="A", code="A"); db.session.add(st); db.session.commit()
        # 脫離 seed mode：一位已建臉的 super_admin + 已核准裝置
        import numpy as np
        sa = User(name="s", role="super_admin", store_id=None); sa.set_password("111111")
        sa.face_encoding = np.zeros(128).tobytes()
        emp = User(name="e", role="employee", store_id=st.id); emp.set_password("222222")
        db.session.add_all([sa, emp])
        db.session.add(Device(client_uid="dev", is_approved=True))
        db.session.commit()
        ids = {"sa": sa.id, "emp": emp.id}
    app._ids = ids
    return app


def _client(app, user_id, last_offset):
    c = app.test_client(); c.set_cookie("device_uid", "dev")
    with c.session_transaction() as s:
        s["user_id"] = user_id
        s["_last_request_at"] = int(time.time()) - last_offset
    return c


def test_short_idle_locks_reauth_required(app):
    # 閒置 6 分（>300s，<1800s）→ reauth_required、session 未清
    c = _client(app, app._ids["sa"], last_offset=360)
    r = c.get("/admin/users")
    assert r.status_code == 401 and r.get_json()["status"] == "reauth_required"
    with c.session_transaction() as s:
        assert s.get("user_id") == app._ids["sa"]      # session 未清


def test_active_within_threshold_ok(app):
    c = _client(app, app._ids["sa"], last_offset=10)   # 剛用過
    r = c.get("/admin/users")
    assert not (r.status_code == 401 and r.get_json().get("status") == "reauth_required")


def test_long_idle_full_logout(app):
    c = _client(app, app._ids["sa"], last_offset=2000)  # >1800 完全登出
    r = c.get("/admin/users")
    assert r.status_code == 401 and r.get_json()["status"] == "session_expired"


def test_reverify_ok_unlocks(app):
    c = _client(app, app._ids["sa"], last_offset=360)   # 鎖定中
    assert c.get("/admin/users").get_json()["status"] == "reauth_required"
    r = c.post("/auth/reverify", json={"password": "111111"})
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    # 解鎖後續請求不再 reauth_required
    assert c.get("/admin/users").get_json().get("status") != "reauth_required"


def test_reverify_wrong_pin(app):
    c = _client(app, app._ids["sa"], last_offset=360)
    r = c.post("/auth/reverify", json={"password": "000000"})
    assert r.get_json()["status"] == "wrong_password"
    # 仍鎖定
    assert c.get("/admin/users").get_json()["status"] == "reauth_required"


def test_reverify_no_session(app):
    c = app.test_client(); c.set_cookie("device_uid", "dev")
    r = c.post("/auth/reverify", json={"password": "111111"})
    assert r.status_code == 401 and r.get_json()["status"] == "not_logged_in"
```

- [ ] **Step 2: 跑確認 fail**

Run: `.venv/bin/python -m pytest tests/test_reauth_lock.py -q` → FAIL（gate 未二階段、`/auth/reverify` 未定義）。

- [ ] **Step 3: config**

`app/config.py` 的 `Config` 內（LOGIN_ 區塊附近）加：
```python
    # 重驗鎖：閒置超過此秒數即需重驗 PIN（<閒置完全登出 1800）。
    REAUTH_LOCK_SECONDS = int(os.environ.get("REAUTH_LOCK_SECONDS", "300"))
```

- [ ] **Step 4: 改 `_idle_gate`（`app/auth/gates.py`）**

確認頂部有 `from flask import request, session, jsonify, current_app`（若缺 `current_app` 補上）。把 `_idle_gate` 改為：
```python
    @app.before_request
    def _idle_gate():
        path = request.path or ""
        if _is_exempt(path):
            return None
        if not session.get("user_id"):
            return None
        now = int(time.time())
        last = session.get("_last_request_at")
        if last is not None and now - last > IDLE_MAX_SECONDS:
            session.clear()
            return jsonify(status="session_expired"), 401
        if path == "/auth/reverify":
            return None  # 解鎖端點：不在此滑動/不鎖，交給 view（成功才刷新）
        lock_secs = current_app.config.get("REAUTH_LOCK_SECONDS", 300)
        if last is not None and now - last > lock_secs:
            return jsonify(status="reauth_required"), 401  # 鎖定：不清 session、不滑動
        session["_last_request_at"] = now  # 滑動續期
        return None
```

- [ ] **Step 5: `/auth/reverify` 端點（`app/auth/routes.py`）**

`logout()` 前加（`attempt_key`/`check_locked`/`record_failure`/`clear_attempts`/`User`/`session` 皆已 import）：
```python
@auth_bp.post("/reverify")
def reverify():
    """短閒置鎖解鎖：只收 PIN，驗證 session 內同一使用者；不清/不發 session。"""
    uid = session.get("user_id")
    if not uid:
        return jsonify(status="not_logged_in"), 401
    user = User.query.filter_by(id=uid, active=True).filter(User.deleted_at.is_(None)).first()
    if user is None:
        session.clear()
        return jsonify(status="not_logged_in"), 401
    key = attempt_key()
    if check_locked(key) is not None:
        return jsonify(status="too_many_attempts", message="嘗試過多，請 30 分鐘後再試"), 429
    data = request.get_json(silent=True) or {}
    password = str(data.get("password") or "")
    if not user.check_password(password):
        record_failure(key, "reauth_wrong_password")
        return jsonify(status="wrong_password")
    clear_attempts(key)
    session["_last_request_at"] = int(time.time())  # 解鎖續期
    return jsonify(status="ok")
```

- [ ] **Step 6: 跑確認 pass**

Run: `.venv/bin/python -m pytest tests/test_reauth_lock.py -q` → 全綠。

- [ ] **Step 7: 既有不回歸 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠（既有測試 `_last_request_at` 多為 now、閒置<門檻，不觸發鎖）。
> ⚠️ 若有既有測試把 `_last_request_at` 設成很舊（>300s）而預期成功，會因新鎖而回歸——實測若壞，回報（預期無：既有測試多用 `int(time.time())`）。
```bash
git add app/config.py app/auth/gates.py app/auth/routes.py tests/test_reauth_lock.py
git commit -m "feat(security): 二階段閒置鎖（短閒置→reauth_required）+ /auth/reverify PIN 解鎖"
```

---

## Task 2: 前端 PIN 鎖畫面 + 掛 wrapper

**Files:** Create `app/static/js/reauth_lock.js`；Modify `app/static/js/admin_api.js`、`expenses_api.js`、`mb_util.js`

- [ ] **Step 1: 讀既有模式對齊**

先讀 `app/static/js/location_block.js`（`isLocationBlocked`/`reportIfLocationBlocked`/`showLocationBlocked` 全屏畫面結構與如何被 3 個 wrapper 呼叫）、以及登入 PIN 輸入的既有樣式（`auth.js` / `index.html` 的 PIN 鍵盤/輸入框 class）。**比照**其結構寫本 task，不新造樣式系統。

- [ ] **Step 2: 寫 `reauth_lock.js`**

`app/static/js/reauth_lock.js`（比照 `location_block.js`）：
```javascript
// 短閒置鎖：後端回 {status:"reauth_required"} 時跳全屏 PIN 鎖，重驗 PIN 解鎖（不登出、不用臉）。
let _showing = false;

export function isReauthRequired(status, data) {
  return status === 401 && data && data.status === 'reauth_required';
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
      <input id="reauth-pin" type="password" inputmode="numeric" maxlength="6"
             autocomplete="off" class="reauth-input" />
      <div id="reauth-msg" class="reauth-msg"></div>
      <button id="reauth-go" type="button" class="wk-btn wk-btn-primary">解鎖</button>
    </div>`;
  document.body.appendChild(ov);
  const input = ov.querySelector('#reauth-pin');
  const msg = ov.querySelector('#reauth-msg');
  input.focus();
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

export function reportIfReauthRequired(status, data) {
  if (isReauthRequired(status, data)) showReauthLock();
}
```
> `.modal-backdrop`/`.wk-btn` 沿用既有；`.reauth-box`/`.reauth-title`/`.reauth-input`/`.reauth-msg` 若無對應樣式，於 `app/static/css/app.css` 加**少量**規則（比照 `location_block` 全屏盒的既有樣式，勿新造系統）。

- [ ] **Step 3: 掛進 3 個 wrapper**

比照各檔已呼叫 `reportIfLocationBlocked` 的地方，緊接著呼叫 `reportIfReauthRequired`：
- `app/static/js/admin_api.js`：`req()` 內（`reportIfLocationBlocked` 附近）加 `import { reportIfReauthRequired } from './reauth_lock.js';` 與呼叫。
- `app/static/js/expenses_api.js`：`jsonFetch()` 內同法。
- `app/static/js/mb_util.js`：`postJSON()` 內同法。
> 三處都是「拿到 status+data 後、回傳前」呼叫 `reportIfReauthRequired(status, data)`。

- [ ] **Step 4: 前後端測試 + 手動 QA + commit**

Run: `node --test tests/js/*.mjs` → 全綠；`.venv/bin/python -m pytest -q` → 全綠。
> 手動 QA：登入後閒置 >5 分（或暫時把 `REAUTH_LOCK_SECONDS` 設小）→ 動任一操作 → 跳 PIN 鎖 → 輸對 PIN 解鎖續用、輸錯顯示 PIN 錯誤、連錯觸發鎖定。
```bash
git add app/static/js/reauth_lock.js app/static/js/admin_api.js app/static/js/expenses_api.js app/static/js/mb_util.js app/static/css/app.css
git commit -m "feat(security): 前端短閒置 PIN 鎖畫面 + 掛 fetch wrapper（reauth_required→重驗 PIN）"
```

---

## Self-Review（對照 spec）
- config `REAUTH_LOCK_SECONDS`：Task 1 ✔。
- `_idle_gate` 二階段（reverify 早退、鎖不清/不滑、長閒置登出）：Task 1 ✔。
- `/auth/reverify`（PIN-only 同使用者、錯誤記鎖定、成功刷新、不清/不發 session）：Task 1 ✔。
- 前端 `reauth_required` → PIN 鎖 → reverify：Task 2 ✔。
- **Placeholder scan**：Task 2「讀既有樣式對齊」屬既有模式對齊（非空白）。
- **Type consistency**：gate 回 `reauth_required`、reverify 回 `ok/wrong_password/not_logged_in/too_many_attempts` 前後端一致；`reportIfReauthRequired(status,data)` 與三 wrapper 呼叫一致。
- **不回歸**：鎖僅在閒置>門檻觸發，既有測試 `_last_request_at≈now` 不觸發。
