# 會計專屬 Authenticator（TOTP）登入 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 讓會計改用 Microsoft Authenticator（標準 TOTP）動態碼取代人臉登入，密鑰加密存放，經理負責設定/重設。

**Architecture:** 新增第二組「會計暗號」路由到「PIN + 動態碼」登入變體（不擷臉）；後端新 `/auth/verify-totp` 只驗會計、一般 `/auth/verify` 排除會計；TOTP 密鑰以 Fernet 加密存 `User.totp_secret_enc`；經理在帳號頁「設定/重設驗證器」產 QR。

**Tech Stack:** Flask/pytest；`pyotp`（TOTP）、`segno`（QR，純 Python）、`cryptography.fernet`（已裝，對稱加密）；前端 ES module + `node --test`；alembic migration。

Spec：`docs/superpowers/specs/2026-07-31-accountant-totp-authenticator-design.md`

## Global Constraints

- **只有 `accountant` 走 TOTP**；員工/主管/經理維持 PIN+臉，完全不動。
- **會計只能走 TOTP**：一般 `/auth/verify` 的比對池**排除 accountant**；會計只能經 `/auth/verify-totp`。
- **TOTP 密鑰一律加密存**：DB 欄位 `User.totp_secret_enc` 存 Fernet 密文，**永不存明碼 base32**；明碼只在設定當下的 provisioning_uri/QR 出現一次。
- **金鑰未設則停用**：`TOTP_ENCRYPTION_KEY` 未設時 `totp_enabled()` 回 False → 設定端點回明確錯誤、驗證端點視同無會計可驗，**不得 500**。
- **會計暗號** config `ACCOUNTANT_TRIGGER_CODE` 預設 `"0/64"`（計算機序列 0÷64=）；與一般 `EXPENSE_TRIGGER_CODE="078*2"` 並存。
- **會計閒置** `ACCOUNTANT_IDLE_MAX_SECONDS` 預設 `1800`（30 分）；其他角色維持 `IDLE_MAX_SECONDS`（900）。
- **裝置綁定不變**（會計裝置仍需核准）。動態碼失敗計入既有登入鎖定（現為永久鎖）。
- 動 `app/static/*` 必同 commit bump `app/static/sw.js`（現 `calc-v106`）。
- 測試指令 `.venv/bin/python -m pytest`；前端 `node --test tests/js/*.mjs`。依賴走 uv。

## 檔案結構

- 新：`app/security/totp_crypto.py`——`totp_enabled()`/`encrypt_secret()`/`decrypt_secret()`（Fernet）。
- 新：`app/security/totp_service.py`——`new_secret()`/`provisioning_uri()`/`qr_data_uri()`/`verify_code()`（pyotp+segno 包一層，好測、好換）。
- 改：`app/models/user.py`＋新 migration——`totp_secret_enc`。
- 改：`app/config.py`——`TOTP_ENCRYPTION_KEY`/`ACCOUNTANT_TRIGGER_CODE`/`ACCOUNTANT_IDLE_MAX_SECONDS`。
- 改：`app/admin/routes.py`——`totp/setup` 端點＋建會計免臉。
- 改：`app/auth/routes.py`——一般 verify 排除會計＋`verify-totp`。
- 改：`app/auth/gates.py`——角色專屬閒置。
- 改：`app/web/routes.py`——下發會計暗號 hash。
- 改：`app/static/js/{main.js,auth.js,admin_accounts.js,admin_api.js}`＋`sw.js`。
- 測試：對應 `tests/`。

---

### Task 1: 依賴 + crypto helper + TOTP service + config

**Files:**
- Create: `app/security/totp_crypto.py`, `app/security/totp_service.py`
- Modify: `app/config.py`, `requirements.in`, `requirements.txt`
- Test: `tests/test_totp_crypto.py`

**Interfaces — Produces:**
- `app.security.totp_crypto.totp_enabled() -> bool`（`TOTP_ENCRYPTION_KEY` 有值）
- `encrypt_secret(base32: str) -> str`（Fernet 密文字串）；`decrypt_secret(cipher: str) -> str`（回 base32）
- `app.security.totp_service.new_secret() -> str`（pyotp base32）；`provisioning_uri(secret, account_name) -> str`；`qr_data_uri(uri) -> str`（`data:image/...;base64,...`）；`verify_code(secret, code) -> bool`（valid_window=1）

- [ ] **Step 1: 裝依賴**

Run: `uv pip install pyotp segno` （裝進 venv）
把 `pyotp` 與 `segno` 加到 `requirements.in`，再 `uv pip compile requirements.in -o requirements.txt --generate-hashes --strip-extras`。
驗證：`.venv/bin/python -c "import pyotp, segno; print('ok')"` → `ok`

- [ ] **Step 2: config 三個新設定**

`app/config.py` 加（放在既有設定區）：
```python
    TOTP_ENCRYPTION_KEY = os.environ.get("TOTP_ENCRYPTION_KEY", "")
    ACCOUNTANT_TRIGGER_CODE = os.environ.get("ACCOUNTANT_TRIGGER_CODE", "0/64")
    ACCOUNTANT_IDLE_MAX_SECONDS = int(os.environ.get("ACCOUNTANT_IDLE_MAX_SECONDS", "1800"))
```

- [ ] **Step 3: 寫失敗測試 `tests/test_totp_crypto.py`**

```python
import pytest
from app import create_app
from app.config import TestConfig


def _app(key):
    class C(TestConfig):
        TOTP_ENCRYPTION_KEY = key
    return create_app(C)


def test_totp_enabled_reflects_key():
    from cryptography.fernet import Fernet
    from app.security.totp_crypto import totp_enabled
    with _app("").app_context():
        assert totp_enabled() is False
    with _app(Fernet.generate_key().decode()).app_context():
        assert totp_enabled() is True


def test_encrypt_decrypt_roundtrip_and_not_plaintext():
    from cryptography.fernet import Fernet
    from app.security.totp_crypto import encrypt_secret, decrypt_secret
    with _app(Fernet.generate_key().decode()).app_context():
        s = "JBSWY3DPEHPK3PXP"
        c = encrypt_secret(s)
        assert c != s and s not in c          # 不是明碼
        assert decrypt_secret(c) == s          # 可還原


def test_service_secret_uri_qr_verify():
    import pyotp
    from app.security.totp_service import new_secret, provisioning_uri, qr_data_uri, verify_code
    s = new_secret()
    assert len(s) >= 16
    uri = provisioning_uri(s, "會計A")
    assert uri.startswith("otpauth://totp/")
    qr = qr_data_uri(uri)
    assert qr.startswith("data:image/")
    assert verify_code(s, pyotp.TOTP(s).now()) is True
    assert verify_code(s, "000000") in (True, False)   # 不炸即可
```

Run: `.venv/bin/python -m pytest tests/test_totp_crypto.py -q` → FAIL（模組未建）。

- [ ] **Step 4: 實作 `app/security/totp_crypto.py`**

```python
from flask import current_app
from cryptography.fernet import Fernet


def totp_enabled():
    return bool(current_app.config.get("TOTP_ENCRYPTION_KEY"))


def _fernet():
    key = current_app.config.get("TOTP_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError("TOTP_ENCRYPTION_KEY 未設定")
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt_secret(base32):
    return _fernet().encrypt(base32.encode()).decode()


def decrypt_secret(cipher):
    return _fernet().decrypt(cipher.encode()).decode()
```

- [ ] **Step 5: 實作 `app/security/totp_service.py`**

```python
import base64
import io
import pyotp
import segno


def new_secret():
    return pyotp.random_base32()


def provisioning_uri(secret, account_name):
    return pyotp.totp.TOTP(secret).provisioning_uri(name=account_name, issuer_name="雜支系統")


def qr_data_uri(uri):
    buf = io.BytesIO()
    segno.make(uri, error="m").save(buf, kind="png", scale=5)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"data:image/png;base64,{b64}"


def verify_code(secret, code):
    try:
        return pyotp.TOTP(secret).verify(str(code or ""), valid_window=1)
    except Exception:
        return False
```

- [ ] **Step 6: 跑測試（綠）**

Run: `.venv/bin/python -m pytest tests/test_totp_crypto.py -q` → PASS。

- [ ] **Step 7: Commit**

```bash
git add app/security/totp_crypto.py app/security/totp_service.py app/config.py requirements.in requirements.txt tests/test_totp_crypto.py
git commit -m "feat(totp): pyotp/segno 依賴 + Fernet 加密 helper + TOTP service + config"
```

---

### Task 2: `User.totp_secret_enc` 欄位 + migration

**Files:**
- Modify: `app/models/user.py`
- Create: `migrations/versions/<hash>_add_totp_secret_enc.py`
- Test: `tests/test_user_totp_field.py`

**Interfaces — Produces:** `User.totp_secret_enc`（`db.String`/`Text`, nullable）。

- [ ] **Step 1: 加欄位**

`app/models/user.py` 的 `User` 加：
```python
    totp_secret_enc = db.Column(db.Text, nullable=True)   # Fernet 密文；只會計用；明碼永不入庫
```

- [ ] **Step 2: 產 migration**

Run: `FLASK_APP=wsgi.py .venv/bin/python -m flask db migrate -m "add totp_secret_enc to users"`
檢查產出的 migration：`upgrade()` 應 `op.add_column('users', sa.Column('totp_secret_enc', sa.Text(), nullable=True))`；`downgrade()` drop_column。若自動產的內容不對就手改成上述。

- [ ] **Step 3: 套用 migration + 寫測試**

Run: `FLASK_APP=wsgi.py .venv/bin/python -m flask db upgrade`

`tests/test_user_totp_field.py`：
```python
from app.extensions import db
from app.models import User


def test_totp_secret_enc_defaults_none_and_settable(app):
    with app.app_context():
        db.create_all()
        u = User(name="會計A", role="accountant"); u.set_password("123456")
        db.session.add(u); db.session.commit()
        assert u.totp_secret_enc is None
        u.totp_secret_enc = "cipher"; db.session.commit()
        assert db.session.get(User, u.id).totp_secret_enc == "cipher"
```

- [ ] **Step 4: 跑測試（綠）+ 確認 single head**

Run: `.venv/bin/python -m pytest tests/test_user_totp_field.py -q` → PASS
Run: `FLASK_APP=wsgi.py .venv/bin/python -m flask db heads` → 單一 head。

- [ ] **Step 5: Commit**

```bash
git add app/models/user.py migrations/versions/ tests/test_user_totp_field.py
git commit -m "feat(totp): User.totp_secret_enc 欄位 + migration"
```

---

### Task 3: 建會計帳號免臉（create_user + approve_device）

**Files:**
- Modify: `app/admin/routes.py`（`create_user`、`approve_device` new_user 分支）
- Test: `tests/test_create_user_face.py`（追加）

- [ ] **Step 1: 寫失敗測試**

在 `tests/test_create_user_face.py` 末尾加（沿用該檔 `_Cfg`（`REQUIRE_FACE_ON_CREATE=True`）/`app`/`_c`）：
```python
def test_create_accountant_without_face_ok(app):
    r = _c(app).post("/admin/users", json={"name": "會計X", "password": "123456", "role": "accountant"})
    assert r.status_code == 200 and r.get_json()["status"] == "ok"


def test_create_employee_without_face_still_blocked(app):
    r = _c(app).post("/admin/users", json={"name": "員工X", "password": "123456",
                                           "role": "employee", "store_id": app._store})
    assert r.status_code == 400 and r.get_json()["status"] == "face_required"
```

Run: `.venv/bin/python -m pytest tests/test_create_user_face.py -q` → 新的 accountant 測試 FAIL（現況會要臉）。

- [ ] **Step 2: create_user 對會計跳過必錄臉**

`create_user` 錄臉檢查（現況：`elif current_app.config.get("REQUIRE_FACE_ON_CREATE", True): return face_required`）改成把會計排除：
```python
        elif role != "accountant" and current_app.config.get("REQUIRE_FACE_ON_CREATE", True):
            return jsonify(status="face_required", message="必須先錄臉才能建立帳號"), 400
```
（有帶 face_image 仍照原邏輯編碼存；只是會計「沒帶臉」時不再被擋。）

- [ ] **Step 3: approve_device new_user 對會計同樣跳過**

`approve_device` 的 new_user 分支同一段錄臉檢查做相同修改（`role != "accountant" and REQUIRE_FACE_ON_CREATE`）。

- [ ] **Step 4: 跑測試（綠）+ 不回歸**

Run: `.venv/bin/python -m pytest tests/test_create_user_face.py tests/test_admin_role_store_binding.py -q` → 全綠。

- [ ] **Step 5: Commit**

```bash
git add app/admin/routes.py tests/test_create_user_face.py
git commit -m "feat(totp): 建會計帳號免錄臉(改用 TOTP)"
```

---

### Task 4: 角色專屬閒置登出（會計 30 分）

**Files:**
- Modify: `app/auth/gates.py`（`_idle_gate`）
- Test: `tests/test_idle_gate_role.py`

- [ ] **Step 1: 讀現況**

先讀 `app/auth/gates.py` `_idle_gate`：確認它現在怎麼取 `IDLE_MAX_SECONDS`、怎麼拿當前使用者 role。以下步驟依現況把「取門檻」改成依 role。

- [ ] **Step 2: 寫失敗測試 `tests/test_idle_gate_role.py`**

```python
import time
from app.extensions import db
from app.models import User, Store, Device


def _login(app, role, idle_ago):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        u = User(name="u", role=role, store_id=(s.id if role in ("employee","manager") else None))
        u.set_password("123456")
        db.session.add_all([u, Device(client_uid="dev1", store_id=s.id, is_approved=True)])
        db.session.commit(); uid = u.id
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    with c.session_transaction() as sess:
        sess["user_id"] = uid
        sess["_last_request_at"] = int(time.time()) - idle_ago
    return c


def test_accountant_idle_20min_not_logged_out(app):
    c = _login(app, "accountant", 20 * 60)          # 20 分 < 30 分
    r = c.get("/reconcile/pending")
    assert r.status_code != 401                      # 未被踢


def test_accountant_idle_31min_logged_out(app):
    c = _login(app, "accountant", 31 * 60)
    r = c.get("/reconcile/pending")
    assert r.status_code == 401


def test_manager_idle_16min_logged_out(app):
    c = _login(app, "manager", 16 * 60)              # 其他角色仍 15 分
    r = c.get("/audit/pending")
    assert r.status_code == 401
```

Run: `.venv/bin/python -m pytest tests/test_idle_gate_role.py -q` → accountant 20 分那條 FAIL（現況 15 分就踢）。

- [ ] **Step 3: `_idle_gate` 依 role 取門檻**

在 `_idle_gate` 取得當前使用者後，把 `IDLE_MAX_SECONDS` 換成：
```python
    idle_max = current_app.config["IDLE_MAX_SECONDS"]
    if user is not None and user.role == "accountant":
        idle_max = current_app.config.get("ACCOUNTANT_IDLE_MAX_SECONDS", 1800)
```
（其餘閒置比較/清 session 邏輯不動；`user` 取法沿用該 gate 內既有方式。）

- [ ] **Step 4: 跑測試（綠）**

Run: `.venv/bin/python -m pytest tests/test_idle_gate_role.py -q` → PASS。

- [ ] **Step 5: Commit**

```bash
git add app/auth/gates.py tests/test_idle_gate_role.py
git commit -m "feat(totp): 會計閒置登出延長至30分(角色專屬門檻)"
```

---

### Task 5: 驗證——一般 verify 排除會計 + `/auth/verify-totp`

**Files:**
- Modify: `app/auth/routes.py`
- Test: `tests/test_verify_totp.py`

**Interfaces — Consumes:** Task1 `totp_service.verify_code`、`totp_crypto.decrypt_secret/totp_enabled`；Task2 `User.totp_secret_enc`。

- [ ] **Step 1: 讀現況**

讀 `app/auth/routes.py`：`_candidate_users()`、`verify()`、`login()`、`attempt_key/check_locked/record_failure/clear_attempts` 用法，照同樣模式寫 `verify_totp`。

- [ ] **Step 2: 寫失敗測試 `tests/test_verify_totp.py`**

```python
import pyotp
from cryptography.fernet import Fernet
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import User, Store, Device
from app.security.totp_crypto import encrypt_secret


class _Cfg(TestConfig):
    TOTP_ENCRYPTION_KEY = Fernet.generate_key().decode()


def _app():
    app = create_app(_Cfg)
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        db.session.add(Device(client_uid="dev1", store_id=s.id, is_approved=True))
        secret = pyotp.random_base32()
        acc = User(name="會計A", role="accountant"); acc.set_password("123456")
        acc.totp_secret_enc = encrypt_secret(secret)
        emp = User(name="員工A", role="employee", store_id=s.id); emp.set_password("123456")
        db.session.add_all([acc, emp]); db.session.commit()
        app._secret = secret; app._store = s.id
    return app


def _client(app):
    c = app.test_client(); c.set_cookie("device_uid", "dev1"); return c


def test_verify_totp_ok(app_totp):
    app = app_totp
    code = pyotp.TOTP(app._secret).now()
    r = _client(app).post("/auth/verify-totp", json={"password": "123456", "code": code})
    assert r.status_code == 200 and r.get_json()["role"] == "accountant"


def test_verify_totp_wrong_code_fails(app_totp):
    r = _client(app_totp).post("/auth/verify-totp", json={"password": "123456", "code": "000000"})
    assert r.get_json()["status"] != "ok"


def test_normal_verify_excludes_accountant(app_totp):
    # 會計即使密碼對，一般 verify 也不放行（且不會因為缺臉而放行）
    r = _client(app_totp).post("/auth/verify", json={"password": "123456"})
    assert r.get_json().get("status") != "ok"
```
（需在 `tests/conftest.py` 或本檔加 `app_totp` fixture 回 `_app()`；若專案 fixture 命名不同，改用等效寫法。）

Run → FAIL（`/auth/verify-totp` 不存在）。

- [ ] **Step 3: 一般 verify 排除會計**

`_candidate_users()`（或 `verify()` 取候選處）過濾掉會計：候選加條件 `User.role != "accountant"`。確認不影響員工/主管/經理。

- [ ] **Step 4: 新增 `/auth/verify-totp`**

在 `app/auth/routes.py` 加（比照 `verify` 的 limiter/lockout/login 模式）：
```python
@auth_bp.post("/verify-totp")
@limiter.limit("20 per minute", exempt_when=lambda: current_app.config.get("TESTING"))
def verify_totp():
    from app.security.totp_crypto import totp_enabled, decrypt_secret
    from app.security.totp_service import verify_code
    key = attempt_key()
    if check_locked(key) is not None:
        return jsonify(status="too_many_attempts", message="嘗試過多，暫時無法使用"), 429
    data = request.get_json(silent=True) or {}
    password = str(data.get("password") or "")
    code = str(data.get("code") or "")

    def _fail(status):
        record_failure(key, status)
        return jsonify(status=status)

    if not totp_enabled():
        return _fail("wrong_password")            # 中性：視同無可驗
    cands = [u for u in User.query.filter_by(role="accountant").all()
             if u.totp_secret_enc and u.check_password(password)]
    if not cands:
        return _fail("wrong_password")
    matched = None
    for u in cands:
        try:
            if verify_code(decrypt_secret(u.totp_secret_enc), code):
                matched = u; break
        except Exception:
            continue
    if matched is None:
        return _fail("code_mismatch")
    clear_attempts(key)
    login(matched)
    return jsonify(status="ok", id=matched.id, name=matched.name,
                   role=matched.role, store_id=matched.store_id)
```

- [ ] **Step 5: 跑測試（綠）+ 不回歸既有 auth 測試**

Run: `.venv/bin/python -m pytest tests/test_verify_totp.py tests/test_auth_verify.py tests/test_login_lockout.py -q` → 全綠（既有 auth 測試名以實際為準）。

- [ ] **Step 6: Commit**

```bash
git add app/auth/routes.py tests/test_verify_totp.py
git commit -m "feat(totp): /auth/verify-totp(會計動態碼登入) + 一般 verify 排除會計"
```

---

### Task 6: 設定/重設驗證器端點

**Files:**
- Modify: `app/admin/routes.py`
- Test: `tests/test_totp_setup.py`

**Interfaces — Produces:** `POST /admin/users/<id>/totp/setup` → `{status:"ok", provisioning_uri, qr}`。

- [ ] **Step 1: 寫失敗測試 `tests/test_totp_setup.py`**

```python
import pyotp
from cryptography.fernet import Fernet
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import User, Store, Device
from app.security.totp_crypto import decrypt_secret


class _Cfg(TestConfig):
    TOTP_ENCRYPTION_KEY = Fernet.generate_key().decode()


def _setup_app():
    app = create_app(_Cfg)
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        sa = User(name="經理", role="super_admin"); sa.set_password("123456")
        acc = User(name="會計A", role="accountant"); acc.set_password("123456")
        emp = User(name="員工A", role="employee", store_id=s.id); emp.set_password("123456")
        db.session.add_all([sa, acc, emp, Device(client_uid="dev1", store_id=s.id, is_approved=True)])
        db.session.commit()
        app._sa, app._acc, app._emp = sa.id, acc.id, emp.id
    return app


def _sa_client(app):
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    with c.session_transaction() as sess:
        import time as _t
        sess["user_id"] = app._sa; sess["_last_request_at"] = int(_t.time())
    return c


def test_setup_accountant_stores_ciphertext_and_returns_qr(app_setup):
    app = app_setup
    r = _sa_client(app).post(f"/admin/users/{app._acc}/totp/setup")
    body = r.get_json()
    assert r.status_code == 200 and body["status"] == "ok"
    assert body["provisioning_uri"].startswith("otpauth://totp/")
    assert body["qr"].startswith("data:image/")
    with app.app_context():
        enc = db.session.get(User, app._acc).totp_secret_enc
        assert enc and "otpauth" not in enc          # 是密文
        secret = decrypt_secret(enc)
        assert pyotp.TOTP(secret).verify(pyotp.TOTP(secret).now())


def test_setup_reset_changes_secret(app_setup):
    app = app_setup
    c = _sa_client(app)
    c.post(f"/admin/users/{app._acc}/totp/setup")
    with app.app_context():
        first = db.session.get(User, app._acc).totp_secret_enc
    c.post(f"/admin/users/{app._acc}/totp/setup")
    with app.app_context():
        assert db.session.get(User, app._acc).totp_secret_enc != first


def test_setup_non_accountant_400(app_setup):
    r = _sa_client(app_setup).post(f"/admin/users/{app_setup._emp}/totp/setup")
    assert r.status_code == 400
```

Run → FAIL（端點不存在）。

- [ ] **Step 2: 實作端點**

`app/admin/routes.py` 加：
```python
@admin_bp.post("/users/<int:uid>/totp/setup")
@role_required("super_admin")
def setup_totp(uid):
    from app.security.totp_crypto import totp_enabled, encrypt_secret
    from app.security.totp_service import new_secret, provisioning_uri, qr_data_uri
    if not totp_enabled():
        return jsonify(status="error", message="TOTP 未啟用（伺服器未設金鑰）"), 400
    target = db.session.get(User, uid)
    if target is None:
        return jsonify(status="error", message="user not found"), 404
    if target.role != "accountant":
        return jsonify(status="error", message="僅會計可設定驗證器"), 400
    secret = new_secret()
    target.totp_secret_enc = encrypt_secret(secret)
    db.session.commit()
    uri = provisioning_uri(secret, target.name)
    return jsonify(status="ok", provisioning_uri=uri, qr=qr_data_uri(uri))
```

- [ ] **Step 3: 跑測試（綠）**

Run: `.venv/bin/python -m pytest tests/test_totp_setup.py -q` → PASS。

- [ ] **Step 4: Commit**

```bash
git add app/admin/routes.py tests/test_totp_setup.py
git commit -m "feat(totp): 經理設定/重設會計驗證器端點(產密鑰加密存+QR)"
```

---

### Task 7: 第二暗號後端下發 + 前端（路由/登入變體/設定鈕/QR）+ bump SW

**Files:**
- Modify: `app/web/routes.py`（下發會計暗號 hash）
- Modify: `app/static/js/main.js`（第二暗號路由）、`app/static/js/auth.js`（會計登入變體）、`app/static/js/admin_accounts.js`（設定/重設鈕 + QR 彈窗）、`app/static/js/admin_api.js`（setupTotp）
- Modify: `app/static/sw.js`（`calc-v106`→`calc-v107`）
- Test: `tests/test_web_secret_hash.py`（後端）；前端 `node --check` + `node --test`

**Interfaces — Consumes:** Task6 `/admin/users/<id>/totp/setup`；Task5 `/auth/verify-totp`。

- [ ] **Step 1: 後端下發會計暗號 hash（先寫測試）**

讀 `app/web/routes.py` `_secret_hash()` 與 index render（現況把 `secret_hash` 傳進 template/app-config）。

`tests/test_web_secret_hash.py`：
```python
import hashlib
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import User, Device, Store


def _app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        sa = User(name="經理", role="super_admin"); sa.set_password("123456")
        sa.face_encoding = b"x" * 8
        db.session.add_all([sa, Device(client_uid="dev1", store_id=s.id, is_approved=True)])
        db.session.commit()
    return app


def test_index_serves_accountant_trigger_hash(app_hash):
    app = app_hash
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    html = c.get("/").get_data(as_text=True)
    want = hashlib.sha256("0/64".encode()).hexdigest()
    assert want in html            # 會計暗號 hash 有下發
```
（若現況把 hash 放進 `#app-config` JSON，斷言改成該 JSON 內含此值；依現況調整。）

Run → FAIL。

- [ ] **Step 2: 後端下發**

`app/web/routes.py`：算 `ACCOUNTANT_TRIGGER_CODE` 的 sha256，和現有 `secret_hash` 一起在 seed/approved 時下發（多帶一個 `accountant_secret_hash` 給 template/app-config）。比照現有 `_secret_hash()` 寫法。

- [ ] **Step 3: 前端 main.js 第二暗號路由**

`app/static/js/main.js` 按 `=` 比對：現有比對一般 hash 成功→`__openAuth`；追加比對 `cfg.accountantSecretHash` 成功→開會計變體（如 `window.__openAuth('totp')` 或新 `__openAuthTotp()`）。沿用 6 秒窗/清空。

- [ ] **Step 4: 前端 auth.js 會計登入變體**

`app/static/js/auth.js`：新增會計登入 modal（**無 video/相機**）：欄位＝密碼(6碼) + 動態碼(6碼)，送 `POST /auth/verify-totp {password, code}`；成功 `showReconcilePanel(identity)`。失敗中性訊息。`openAuth` 加 `mode` 參數或新函式，兩者共用關閉邏輯。

- [ ] **Step 5: 前端 admin_accounts.js 設定/重設鈕 + QR 彈窗 + admin_api.js**

`admin_api.js` 加 `setupTotp: (uid) => req('POST', '/admin/users/' + uid + '/totp/setup')`。
`admin_accounts.js`（isSuper）：帳號列表「會計」那列多一顆「設定/重設驗證器」→ 呼叫 `api.setupTotp(u.id)` → 彈窗顯示回傳的 `qr`（`<img src=qr>`）+ `provisioning_uri` 文字備援 + 關閉鈕。非會計列不顯示此鈕。

- [ ] **Step 6: bump SW** `calc-v106`→`calc-v107`。

- [ ] **Step 7: 語法 + 測試**

Run: `node --check app/static/js/main.js && node --check app/static/js/auth.js && node --check app/static/js/admin_accounts.js && echo OK`
Run: `.venv/bin/python -m pytest tests/test_web_secret_hash.py -q` → PASS
Run: `node --test tests/js/*.mjs` → 綠（若有為 main/auth 寫的既有測試，一併確認）。

- [ ] **Step 8: Commit**

```bash
git add app/web/routes.py app/static/js/main.js app/static/js/auth.js app/static/js/admin_accounts.js app/static/js/admin_api.js app/static/sw.js tests/test_web_secret_hash.py
git commit -m "feat(totp): 會計暗號下發+路由 + PIN+動態碼登入變體 + 經理設定驗證器QR + bump SW v107"
```

---

## Self-Review

**1. Spec coverage：**
- 資料加密存 → Task1(crypto)+Task2(欄位) ✅
- 依賴 pyotp/segno/Fernet → Task1 ✅
- 兩組暗號路由 → Task7(後端下發+main.js) ✅
- 會計登入變體(PIN+碼無相機) → Task7(auth.js) ✅
- 驗證(一般排除會計 + verify-totp 解密驗碼) → Task5 ✅
- 設定/重設 QR → Task6(端點)+Task7(前端鈕/彈窗) ✅
- 會計閒置 30 分 → Task4 ✅
- 建會計免臉 → Task3 ✅
- 金鑰未設停用不 500 → Task5(verify-totp)+Task6(setup) ✅

**2. Placeholder scan：** 無 TBD/TODO；每個 code step 有實碼；「讀現況」步驟為明述動作（_idle_gate 取 user/門檻、_candidate_users、_secret_hash 寫法），非佔位。✅

**3. Type consistency：** `totp_secret_enc`（Task2 定義，Task5/6 使用一致）；`totp_enabled/encrypt_secret/decrypt_secret`（Task1↔5/6）；`new_secret/provisioning_uri/qr_data_uri/verify_code`（Task1↔5/6）；端點 `/auth/verify-totp`、`/admin/users/<id>/totp/setup`、回傳 `provisioning_uri`/`qr` 前後一致。✅
