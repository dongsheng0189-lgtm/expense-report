# Phase 2 P2-b①：登入暴力破解鎖定 + 資安事件 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 對 `/auth/verify` 加「連續失敗鎖定」（DB-backed、跨 worker 有效、key=裝置+真實IP），達門檻即鎖 30 分鐘（指數退避）並寫一筆資安事件；同時修好 P2-d 指出的 rate-limiter key（改用真實 client IP）。

**Architecture:** 純後端。修 `app/extensions.py` 的 `limiter` key_func → 真實 client IP。新增兩個 model：`LoginLock`（每 key 一列的失敗計數/鎖定）、`SecurityEvent`（資安事件，供後續 app 內告警/推播消費）。新增 `app/security/lockout.py`（`attempt_key`/`check_locked`/`record_failure`/`clear_attempts`，達門檻寫 `SecurityEvent`）。接進 `app/auth/verify`（鎖定中→429；失敗→記；成功→清）。alembic migration。正統 TDD（pytest）。**不改**人臉/PIN 比對邏輯、不改前端。

**Tech Stack:** Flask、SQLAlchemy、alembic、pytest。無新第三方套件。

## Global Constraints
- **不改登入的 PIN/人臉比對邏輯**（`verify()` 只在「最前面加鎖定檢查、結尾記錄成敗」外包一層）；不改前端。
- **DB-backed 鎖定**（跨 gunicorn worker 有效）；**key = `device_uid` + 真實 client IP**（`get_real_client_ip`，來自 P2-d `app/security/edge.py`）。
- **門檻（決策，做成 config 預設）**：連續失敗 **5 次 / 10 分鐘 → 鎖 30 分鐘**，**指數退避**（重犯加倍）。
- **失敗定義**：`/auth/verify` 任一非 `ok` 回應（`wrong_password`/`face_mismatch`/`ambiguous`/`face_not_found`/`need_face_enroll`/`store_disabled`）皆記一次失敗；`ok` 清空該 key。
- **鎖定觸發即寫 `SecurityEvent`（type=`login_lockout`）**，供 P2-b② app 內告警 / P2-c 推播消費（本 plan 只產生事件，不做 UI/推播）。
- **不 exempt 測試**（要能測鎖定）；既有測試無 5+ 連續失敗迴圈、且每測試 fresh DB，故不受影響（Task 4 驗證確認）。
- 每個 task 結尾 `.venv/bin/python -m pytest -q` 全綠（基準：本分支目前 577 passed；只增不減）。

## File Structure
| 檔案 | 動作 | 責任 |
|---|---|---|
| `app/extensions.py` | Modify | `limiter` 的 `key_func` → 真實 client IP（P2-d follow-up）。 |
| `app/models/login_lock.py` | **Create** | `LoginLock`：`key`(unique)、`fail_count`、`window_start`、`locked_until`、`lock_count`(退避層級)。 |
| `app/models/security_event.py` | **Create** | `SecurityEvent`：`event_type`、`detail`、`created_at`、`acknowledged_at`、`acknowledged_by`。 |
| `app/models/__init__.py` | Modify | import + `__all__` 加兩個 model。 |
| `app/security/lockout.py` | **Create** | `attempt_key()`/`check_locked(key)`/`record_failure(key, detail)`/`clear_attempts(key)`；達門檻寫 `SecurityEvent`。 |
| `app/config.py` | Modify | `LOGIN_MAX_FAILS=5`、`LOGIN_FAIL_WINDOW_SECONDS=600`、`LOGIN_LOCK_SECONDS=1800`。 |
| `app/auth/routes.py` | Modify（verify 外包一層） | 開頭鎖定檢查→429；結尾依成敗 record/clear。 |
| `migrations/versions/xxxx_*.py` | **Create（flask db migrate 產）** | 建 `login_locks`、`security_events` 表。 |
| `tests/test_login_lockout.py` | **Create** | 鎖定/退避/清空/事件/429 TDD。 |
| `tests/test_ratelimit_key.py` | **Create** | limiter key 用真實 IP。 |

**Interfaces（供 P2-b②/P2-c）**：`SecurityEvent` model（`event_type="login_lockout"`）；`app/security/lockout.py` 的四個函式。

---

## Task 1: rate-limiter key 改用真實 client IP（P2-d follow-up）

**Files:** Modify `app/extensions.py`；Create `tests/test_ratelimit_key.py`

- [ ] **Step 1: 寫失敗測試**

`tests/test_ratelimit_key.py`：
```python
from app import create_app


class _Cfg:
    TESTING = True
    APP_ENV = "test"
    SECRET_KEY = "t"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    CLOUDFLARE_SHARED_SECRET = "cf-secret"
    CLOUDFLARE_ORIGIN_VERIFY_HEADER = "X-Origin-Verify"


def test_limiter_key_uses_real_client_ip():
    from app.extensions import _client_ip_key
    app = create_app(_Cfg)
    # 經 CF：key = CF-Connecting-IP，而非 remote_addr
    with app.test_request_context(
        headers={"X-Origin-Verify": "cf-secret", "CF-Connecting-IP": "203.0.113.7"},
        environ_base={"REMOTE_ADDR": "10.0.0.1"},
    ):
        assert _client_ip_key() == "203.0.113.7"
    # 未經 CF：退回 remote_addr
    with app.test_request_context(environ_base={"REMOTE_ADDR": "10.0.0.1"}):
        assert _client_ip_key() == "10.0.0.1"
```

- [ ] **Step 2: 跑確認 fail**

Run: `.venv/bin/python -m pytest tests/test_ratelimit_key.py -q` → FAIL（`_client_ip_key` 未定義）

- [ ] **Step 3: 改 `extensions.py`**

把 `limiter` 的 key_func 換成延遲 import `get_real_client_ip` 的小包裝（避免 import cycle）：
```python
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_limiter import Limiter

db = SQLAlchemy()
migrate = Migrate()


def _client_ip_key():
    # 延遲 import 避免與 app.security.edge 的 import cycle；behind CF 用真實 client IP。
    from app.security.edge import get_real_client_ip
    return get_real_client_ip() or "unknown"


limiter = Limiter(key_func=_client_ip_key, default_limits=[], storage_uri="memory://")
```
> 移除舊的 `from flask_limiter.util import get_remote_address` 與 `key_func=get_remote_address`。`storage_uri` 維持 `memory://`（flask_limiter 是粗略外層；真正 DB 鎖定在 Task 3/4）。

- [ ] **Step 4: 跑確認 pass**；**Step 5: 全測試 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠
```bash
git add app/extensions.py tests/test_ratelimit_key.py
git commit -m "fix(security): rate-limiter key 改用真實 client IP（CF 後不再共用單桶）"
```

---

## Task 2: `LoginLock` + `SecurityEvent` model + migration

**Files:** Create `app/models/login_lock.py`、`app/models/security_event.py`；Modify `app/models/__init__.py`；Create migration

- [ ] **Step 1: 寫 model**

`app/models/login_lock.py`：
```python
from datetime import datetime, timezone
from app.extensions import db


class LoginLock(db.Model):
    """每個「裝置+IP」key 一列，記錄失敗次數與鎖定狀態。"""
    __tablename__ = "login_locks"

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(200), unique=True, nullable=False, index=True)
    fail_count = db.Column(db.Integer, nullable=False, default=0)
    window_start = db.Column(db.DateTime, nullable=True)      # 目前失敗窗起點
    locked_until = db.Column(db.DateTime, nullable=True)       # 鎖到何時（UTC）
    lock_count = db.Column(db.Integer, nullable=False, default=0)  # 退避層級
    updated_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
```

`app/models/security_event.py`：
```python
from datetime import datetime, timezone
from app.extensions import db


class SecurityEvent(db.Model):
    """資安事件（如登入鎖定觸發）。供 super_admin app 內告警 / 推播消費。"""
    __tablename__ = "security_events"

    id = db.Column(db.Integer, primary_key=True)
    event_type = db.Column(db.String(50), nullable=False, index=True)  # 'login_lockout' ...
    detail = db.Column(db.Text, nullable=True)                          # 人可讀摘要（含 key/ip 提示）
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )
    acknowledged_at = db.Column(db.DateTime, nullable=True)
    acknowledged_by = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
```

- [ ] **Step 2: 註冊 model**

`app/models/__init__.py`：加
```python
from app.models.login_lock import LoginLock
from app.models.security_event import SecurityEvent
```
並在 `__all__` 加 `"LoginLock", "SecurityEvent"`。

- [ ] **Step 3: 產 migration + upgrade**

```
cd ~/project/report; set -a; . ./.env 2>/dev/null; set +a; export FLASK_APP=wsgi.py SECRET_KEY=${SECRET_KEY:-dev}
.venv/bin/python -m flask db migrate -m "add login_locks and security_events"
.venv/bin/python -m flask db upgrade
```
> 檢查產出的 migration：只建這兩張表（`login_locks`/`security_events`），無誤刪/誤改既有表。若 autogenerate 夾帶無關 diff，手動清乾淨只留這兩表。

- [ ] **Step 4: 全測試 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠（migration 不影響既有）
```bash
git add app/models/login_lock.py app/models/security_event.py app/models/__init__.py migrations/versions/
git commit -m "feat(security): LoginLock + SecurityEvent model + migration"
```

---

## Task 3: `lockout.py` 邏輯（記錄/鎖定/退避/清空/寫事件）

**Files:** Create `app/security/lockout.py`；Modify `app/config.py`；Create `tests/test_login_lockout.py`（本 task 測純邏輯）

**Interfaces:**
- Consumes: `get_real_client_ip`(edge)、`LoginLock`/`SecurityEvent`(models)、`db`。
- Produces: `attempt_key()->str`、`check_locked(key)->datetime|None`、`record_failure(key, detail)->bool(是否剛鎖)`、`clear_attempts(key)`。

- [ ] **Step 1: config**

`app/config.py` 的 `Config` append：
```python
    LOGIN_MAX_FAILS = int(os.environ.get("LOGIN_MAX_FAILS", "5"))
    LOGIN_FAIL_WINDOW_SECONDS = int(os.environ.get("LOGIN_FAIL_WINDOW_SECONDS", "600"))   # 10 分鐘
    LOGIN_LOCK_SECONDS = int(os.environ.get("LOGIN_LOCK_SECONDS", "1800"))                # 30 分鐘
```

- [ ] **Step 2: 寫失敗測試**

`tests/test_login_lockout.py`：
```python
from datetime import datetime, timezone, timedelta
import pytest
from app import create_app
from app.extensions import db


class _Cfg:
    TESTING = True
    APP_ENV = "test"
    SECRET_KEY = "t"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    LOGIN_MAX_FAILS = 5
    LOGIN_FAIL_WINDOW_SECONDS = 600
    LOGIN_LOCK_SECONDS = 1800


@pytest.fixture
def app():
    app = create_app(_Cfg)
    with app.app_context():
        db.create_all()
        yield app


def test_locks_after_max_fails_and_writes_event(app):
    from app.security.lockout import record_failure, check_locked
    from app.models.security_event import SecurityEvent
    with app.test_request_context():
        k = "dev1|203.0.113.5"
        for i in range(4):
            assert record_failure(k, "wrong_password") is False
            assert check_locked(k) is None
        # 第 5 次達門檻 → 剛鎖
        assert record_failure(k, "wrong_password") is True
        assert check_locked(k) is not None
        # 寫了一筆 login_lockout 事件
        assert SecurityEvent.query.filter_by(event_type="login_lockout").count() == 1


def test_success_clears_attempts(app):
    from app.security.lockout import record_failure, clear_attempts, check_locked
    with app.test_request_context():
        k = "dev2|203.0.113.6"
        for _ in range(4):
            record_failure(k, "x")
        clear_attempts(k)
        # 清空後再失敗 4 次仍不鎖
        for _ in range(4):
            assert record_failure(k, "x") is False
        assert check_locked(k) is None


def test_window_expiry_resets_count(app, monkeypatch):
    from app.security import lockout
    from app.models.login_lock import LoginLock
    with app.test_request_context():
        k = "dev3|203.0.113.7"
        for _ in range(4):
            lockout.record_failure(k, "x")
        # 手動把 window_start 撥到窗外
        row = LoginLock.query.filter_by(key=k).first()
        row.window_start = datetime.now(timezone.utc) - timedelta(seconds=700)
        db.session.commit()
        # 下一次失敗視為新窗第一次 → 不鎖
        assert lockout.record_failure(k, "x") is False


def test_backoff_second_lock_longer(app):
    from app.security import lockout
    from app.models.login_lock import LoginLock
    with app.test_request_context():
        k = "dev4|203.0.113.8"
        for _ in range(5):
            lockout.record_failure(k, "x")
        row = LoginLock.query.filter_by(key=k).first()
        first_lock = row.locked_until
        assert row.lock_count == 1
        # 模擬鎖過期後再犯 → 第二次鎖更久（lock_count=2）
        row.locked_until = datetime.now(timezone.utc) - timedelta(seconds=1)
        row.window_start = None
        row.fail_count = 0
        db.session.commit()
        for _ in range(5):
            lockout.record_failure(k, "x")
        row = LoginLock.query.filter_by(key=k).first()
        assert row.lock_count == 2
```

- [ ] **Step 3: 跑確認 fail**

Run: `.venv/bin/python -m pytest tests/test_login_lockout.py -q` → FAIL（module/函式未定義）

- [ ] **Step 4: 寫 `lockout.py`**

`app/security/lockout.py`：
```python
from datetime import datetime, timezone, timedelta

from flask import request, current_app

from app.extensions import db
from app.models.login_lock import LoginLock
from app.models.security_event import SecurityEvent
from app.devices.routes import UID_COOKIE_NAME
from app.security.edge import get_real_client_ip


def _now():
    return datetime.now(timezone.utc)


def attempt_key():
    uid = (request.cookies.get(UID_COOKIE_NAME) or "").strip() or "-"
    ip = get_real_client_ip() or "unknown"
    return f"{uid}|{ip}"


def check_locked(key):
    """回鎖到期時間（UTC）若仍鎖定，否則 None。"""
    row = LoginLock.query.filter_by(key=key).first()
    if not row or not row.locked_until:
        return None
    lu = row.locked_until
    if lu.tzinfo is None:
        lu = lu.replace(tzinfo=timezone.utc)
    return lu if lu > _now() else None


def record_failure(key, detail=""):
    """記一次失敗；若因此達門檻而鎖定，回 True 並寫 SecurityEvent，否則 False。"""
    cfg = current_app.config
    max_fails = cfg.get("LOGIN_MAX_FAILS", 5)
    window = cfg.get("LOGIN_FAIL_WINDOW_SECONDS", 600)
    lock_secs = cfg.get("LOGIN_LOCK_SECONDS", 1800)
    now = _now()

    row = LoginLock.query.filter_by(key=key).first()
    if row is None:
        row = LoginLock(key=key, fail_count=0, lock_count=0)
        db.session.add(row)

    ws = row.window_start
    if ws is not None and ws.tzinfo is None:
        ws = ws.replace(tzinfo=timezone.utc)
    # 窗外或首次 → 開新窗
    if ws is None or (now - ws).total_seconds() > window:
        row.window_start = now
        row.fail_count = 0

    row.fail_count += 1
    row.updated_at = now

    just_locked = False
    if row.fail_count >= max_fails:
        row.lock_count += 1
        backoff = lock_secs * (2 ** (row.lock_count - 1))
        row.locked_until = now + timedelta(seconds=backoff)
        row.window_start = None
        row.fail_count = 0
        just_locked = True
        db.session.add(SecurityEvent(
            event_type="login_lockout",
            detail=f"登入連續失敗達上限，已鎖定 {key}（{int(backoff/60)} 分鐘）。最近：{detail}",
        ))
    db.session.commit()
    return just_locked


def clear_attempts(key):
    """成功登入 → 清空該 key 的失敗計數與鎖定（保留 lock_count 供退避記憶？此處一併清）。"""
    row = LoginLock.query.filter_by(key=key).first()
    if row:
        db.session.delete(row)
        db.session.commit()
```
> 退避記憶：`clear_attempts` 直接刪列（成功即完全重置，含 lock_count）。若要「成功也保留退避層級」屬更嚴格策略，非本期——本期成功即乾淨重來，較不擾民。

- [ ] **Step 5: 跑確認 pass**；**Step 6: 全測試 + commit**
```bash
git add app/security/lockout.py app/config.py tests/test_login_lockout.py
git commit -m "feat(security): 登入鎖定邏輯（5/10min→鎖30min 指數退避）+ 觸發寫資安事件"
```

---

## Task 4: 接進 `/auth/verify`（鎖定→429；失敗→記；成功→清）

**Files:** Modify `app/auth/routes.py`（`verify()` 外包一層）；Modify `tests/test_login_lockout.py`（append 整合測試）

- [ ] **Step 1: 寫失敗測試（整合，走 HTTP）**

`tests/test_login_lockout.py` append（用既有 seeded 帳號的錯誤密碼觸發 wrong_password）：
```python
def test_verify_locks_after_5_wrong_and_returns_429(app):
    # 需最小 seed：至少一個 active user 讓 verify 走完 wrong_password 分支
    from app.models.user import User
    from app.models.store import Store
    with app.app_context():
        s = Store(name="TP", code="TP"); db.session.add(s); db.session.flush()
        u = User(name="e", role="employee", store_id=s.id); u.set_password("111111")
        db.session.add(u); db.session.commit()
    c = app.test_client()
    for _ in range(5):
        r = c.post("/auth/verify", json={"password": "000000", "face_image": "data:x"})
        assert r.status_code == 200  # wrong_password 仍 200（JSON status）
        assert r.get_json()["status"] == "wrong_password"
    # 第 6 次 → 鎖定 429
    r = c.post("/auth/verify", json={"password": "000000", "face_image": "data:x"})
    assert r.status_code == 429
    assert r.get_json()["status"] == "too_many_attempts"
```
> `create_app(_Cfg)` 用 `sqlite:///:memory:`；`db.create_all()` 由本檔 `app` fixture 建表。此測試依賴 device gate——測試環境 `is_seed_mode()` 通常為真（無 super_admin）故 device gate 放行；若不放行，改在 seed 補一個已核准 device 或用既有測試的 seeded fixture 模式。**實作時對齊既有 `tests/test_verify_login.py` 的 seed/裝置放行做法**（那些測試能打 `/auth/verify`）。

- [ ] **Step 2: 跑確認 fail**（目前無鎖定 → 第 6 次仍 wrong_password 200，非 429）

- [ ] **Step 3: 改 `verify()` 外包鎖定**

`app/auth/routes.py`：頂部 import：
```python
from app.security.lockout import attempt_key, check_locked, record_failure, clear_attempts
```
`verify()` 改寫（保留原 PIN/人臉邏輯，只在頭尾加）：
```python
@auth_bp.post("/verify")
@limiter.limit("20 per minute", exempt_when=lambda: current_app.config.get("TESTING"))
def verify():
    key = attempt_key()
    if check_locked(key) is not None:
        return jsonify(status="too_many_attempts", message="嘗試過多，請 30 分鐘後再試"), 429

    data = request.get_json(silent=True) or {}
    password = str(data.get("password") or "")
    face_image = data.get("face_image")

    def _fail(payload, code=None):
        record_failure(key, payload.get("status", ""))
        return (jsonify(**payload), code) if code else jsonify(**payload)

    pin_users = [u for u in _candidate_users() if u.check_password(password)]
    if not pin_users:
        return _fail({"status": "wrong_password"})

    face_enrolled = [u for u in pin_users if u.face_encoding is not None]
    if not face_enrolled:
        return _fail({"status": "need_face_enroll"})
    if not face_image:
        return _fail({"status": "face_mismatch"})

    try:
        img_bytes = base64.b64decode(str(face_image).split(",")[-1])
    except (binascii.Error, ValueError):
        img_bytes = b""
    submitted = encode_face_async(img_bytes)
    if submitted is None:
        return _fail({"status": "face_not_found"})

    matched, info = best_match_among(face_enrolled, submitted)
    if matched is None:
        return _fail({"status": "ambiguous" if info.get("ambiguous") else "face_mismatch"})

    if matched.store_id and matched.store and not matched.store.active:
        return _fail({"status": "store_disabled"})

    clear_attempts(key)
    login(matched)
    return jsonify(status="ok", id=matched.id, name=matched.name,
                   role=matched.role, store_id=matched.store_id)
```
> 只把每個原本的 `return jsonify(status=...)` 失敗分支換成 `_fail({...})`（記一次失敗），成功前 `clear_attempts(key)`。PIN/人臉判斷邏輯**一字未改**。

- [ ] **Step 4: 跑確認 pass**；**Step 5: 既有登入測試不回歸**

Run: `.venv/bin/python -m pytest tests/test_login_lockout.py tests/test_verify_login.py -q` → 全綠
> ⚠️ 確認 `tests/test_verify_login.py` 既有案例（wrong_password/ambiguous/malformed 等）未因 record_failure 而壞——它們單次或少次失敗，不觸鎖；但若某案例在同一 key 連續失敗 ≥5，需補 `clear_attempts` 或拆 key。實測若壞，回報。

- [ ] **Step 6: 全測試 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠
```bash
git add app/auth/routes.py tests/test_login_lockout.py
git commit -m "feat(security): /auth/verify 接入登入鎖定（鎖定→429、失敗記錄、成功清空）"
```

---

## Self-Review（對照 spec §L3）
**Spec coverage**：DB-backed 跨 worker 鎖定（Task2/3）✔ / key=裝置+真實IP（Task3 `attempt_key`）✔ / 5次/10分→鎖30分+指數退避（Task3）✔ / 觸發寫 SecurityEvent（Task3）✔ / 接進 verify 鎖定→429（Task4）✔ / rate-limiter key 修真實IP（Task1）✔ / 供 P2-b②/P2-c 的 SecurityEvent（Task2 產出）✔。
**Placeholder scan**：無 TBD；每步完整程式碼/指令/預期。**待實作對齊（非 placeholder）**：Task4 測試的 device gate 放行方式對齊 `tests/test_verify_login.py`（那些測試能打 verify）。
**Type consistency**：`attempt_key()->str`/`check_locked->datetime|None`/`record_failure->bool`/`clear_attempts` 跨 Task3↔4 一致；`SecurityEvent.event_type="login_lockout"` 與 P2-b② 消費端約定一致。

## 風險 / 注意
- **時區**：DB 存 UTC；`check_locked`/`record_failure` 統一用 aware UTC 比較（sqlite 取回可能 naive → 補 tzinfo）。程式已處理。
- **既有測試**：無 5+ 連續失敗迴圈，且每測試 fresh DB → 不受鎖定影響（Task4 Step5 驗證）。
- **成功即清 lock_count**：本期採「成功完全重置」（不擾民）；更嚴格的「保留退避記憶」屬未來。
- **與 flask_limiter 關係**：flask_limiter「20/min」是粗略外層（memory://、測試 exempt）；真正的縱深鎖定是本 plan 的 DB 版（測試不 exempt）。兩者並存。
- **告警 UI / 推播不在本 plan**：只產生 `SecurityEvent`；P2-b② 做 app 內告警、P2-c 做 Web Push。
