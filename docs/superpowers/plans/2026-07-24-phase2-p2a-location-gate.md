# Phase 2 P2-a：地點閘（IP 白名單）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** employee/manager 只能從本店 `allowed_ips` 使用（回家不能用、連登入都拒）；accountant/super_admin 豁免。

**Architecture:** `Store.allowed_ips`(JSON) + 純函式 `ip_allowed`/`location_ok_for`（`app/security/location.py`）+ `_location_gate`（`gates.py`，device/idle 閘後）+ `verify()` 登入同步檢查。總開關 `LOCATION_GATE_ENABLED`（預設 False，prod 開）。真實 IP 用 P2-d 的 `get_real_client_ip`。super_admin 在店別管理維護每店 IP + 一鍵設 IP。

**Tech Stack:** Flask、SQLAlchemy、alembic、標準庫 `ipaddress`、pytest。無新第三方套件。

## Global Constraints
- **真實 IP** 一律 `app/security/edge.py` 的 `get_real_client_ip()`；絕不信 XFF 最左值。
- **fail-closed**：某店 `allowed_ips` 空/未設 → 該店 employee/manager 一律擋。
- **`LOCATION_GATE_ENABLED` 預設 False**：dev/測試關（保既有測試）；閘關時全放行。
- 受限角色 `employee`/`manager`；豁免 `accountant`/`super_admin`。
- 擋回應：`jsonify(status="location_blocked"), 403`；前端文案「目前無法使用」（不揭露原因）。
- 不破壞既有 device/idle/role 守門。TDD。每 task 結尾 `.venv/bin/python -m pytest -q` 全綠（基準 604，只增不減）。

## File Structure
| 檔案 | 動作 | 責任 |
|---|---|---|
| `app/models/store.py` | Modify | 加 `allowed_ips` + `get_allowed_ips`/`set_allowed_ips`。 |
| `migrations/versions/xxxx_*.py` | Create | stores 加 allowed_ips。 |
| `app/config.py` | Modify | 加 `LOCATION_GATE_ENABLED`。 |
| `app/security/location.py` | Create | `ip_allowed`/`location_ok_for`。 |
| `app/auth/gates.py` | Modify | 加 `_location_gate`。 |
| `app/auth/routes.py` | Modify | `verify()` 登入同步檢查。 |
| `app/admin/routes.py` | Modify | set allowed-ips / add-current 端點；GET stores 加 allowed_ips。 |
| `app/static/js/super_stores_mobile.js`、`admin.js` 店別、`admin_api.js`、通用回應處理 | Modify | 維護 UI + 一鍵 + 友善擋畫面。 |
| `tests/test_location.py`、`tests/test_location_gate.py`、`tests/test_admin_store_ip.py` | Create | 純函式 / 閘 / 端點 TDD。 |

**Interfaces（供後續 task）**：`ip_allowed(ip:str, allowed:list[str])->bool`、`location_ok_for(user, ip:str)->bool`、`Store.get_allowed_ips()->list[str]`、`Store.set_allowed_ips(list)`。

---

## Task 1: `Store.allowed_ips` + helpers + migration

**Files:** Modify `app/models/store.py`；Create migration；Test `tests/test_location.py`（先測 model helper）

- [ ] **Step 1: 寫失敗測試**

`tests/test_location.py`：
```python
from app.models.store import Store


def test_store_allowed_ips_roundtrip():
    s = Store(name="A", code="A")
    assert s.get_allowed_ips() == []          # None → []
    s.set_allowed_ips(["1.2.3.4", "10.0.0.0/24"])
    assert s.allowed_ips is not None          # 存成 JSON 字串
    assert s.get_allowed_ips() == ["1.2.3.4", "10.0.0.0/24"]


def test_store_allowed_ips_bad_json_returns_empty():
    s = Store(name="A", code="A")
    s.allowed_ips = "not-json"
    assert s.get_allowed_ips() == []
```

- [ ] **Step 2: 跑確認 fail**

Run: `.venv/bin/python -m pytest tests/test_location.py -q` → FAIL（欄位/方法未定義）。

- [ ] **Step 3: 改 `app/models/store.py`**

頂部加 `import json`。`Store` 內 `viewable` 欄後加：
```python
    allowed_ips = db.Column(db.Text, nullable=True)  # JSON 陣列字串（IP/CIDR）；None/空=未設定
```
class 內加方法：
```python
    def get_allowed_ips(self):
        if not self.allowed_ips:
            return []
        try:
            v = json.loads(self.allowed_ips)
            return [str(x) for x in v] if isinstance(v, list) else []
        except (ValueError, TypeError):
            return []

    def set_allowed_ips(self, ips):
        self.allowed_ips = json.dumps(list(ips))
```

- [ ] **Step 4: 跑確認 pass**

Run: `.venv/bin/python -m pytest tests/test_location.py -q` → PASS。

- [ ] **Step 5: 產 migration + upgrade**

```bash
cd ~/project/report; set -a; . ./.env 2>/dev/null; set +a; export FLASK_APP=wsgi.py SECRET_KEY=${SECRET_KEY:-dev}
.venv/bin/python -m flask db migrate -m "add stores.allowed_ips (location gate)"
.venv/bin/python -m flask db upgrade
```
> 檢查產出：只 `add_column('stores','allowed_ips')`。若 autogenerate 夾帶既有 `expenses.last_modified_by` drift，手動清乾淨只留 allowed_ips。

- [ ] **Step 6: 全測試 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠。
```bash
git add app/models/store.py migrations/versions/ tests/test_location.py
git commit -m "feat(location): Store.allowed_ips + get/set helper + migration"
```

---

## Task 2: `ip_allowed` / `location_ok_for` + config 開關

**Files:** Create `app/security/location.py`；Modify `app/config.py`；Test `tests/test_location.py`（append）

**Interfaces:** Produces `ip_allowed`、`location_ok_for`。

- [ ] **Step 1: 寫失敗測試**

`tests/test_location.py` append：
```python
def test_ip_allowed_exact_and_cidr():
    from app.security.location import ip_allowed
    assert ip_allowed("1.2.3.4", ["1.2.3.4"]) is True
    assert ip_allowed("1.2.3.5", ["1.2.3.4"]) is False
    assert ip_allowed("10.0.0.7", ["10.0.0.0/24"]) is True
    assert ip_allowed("10.0.1.7", ["10.0.0.0/24"]) is False
    assert ip_allowed("1.2.3.4", []) is False          # 空清單 fail-closed
    assert ip_allowed("", ["1.2.3.4"]) is False         # 壞 IP
    assert ip_allowed("not-ip", ["1.2.3.4"]) is False


def test_location_ok_for_roles(app):
    from app.security.location import location_ok_for
    from app.extensions import db
    from app.models.user import User
    from app.models.store import Store
    with app.app_context():
        st = Store(name="A", code="A"); db.session.add(st); db.session.flush()
        st.set_allowed_ips(["1.2.3.4"]); db.session.commit()
        emp = User(name="e", role="employee", store_id=st.id)
        acc = User(name="a", role="accountant", store_id=None)
        db.session.add_all([emp, acc]); db.session.commit()
        assert location_ok_for(acc, "9.9.9.9") is True          # 豁免
        assert location_ok_for(emp, "1.2.3.4") is True           # 本店 IP
        assert location_ok_for(emp, "9.9.9.9") is False          # 非本店
        empless = User(name="x", role="employee", store_id=None)
        assert location_ok_for(empless, "1.2.3.4") is False      # 無 store
```
> `app` fixture 用既有 `tests/conftest.py` 的（`TestConfig`）。若該 fixture 未建表，測試內 `db.create_all()`（比照其他測試）。

- [ ] **Step 2: 跑確認 fail** → `app.security.location` 未定義。

- [ ] **Step 3: 寫 `app/security/location.py`**

```python
import ipaddress


def ip_allowed(client_ip, allowed):
    try:
        ip = ipaddress.ip_address((client_ip or "").strip())
    except ValueError:
        return False
    for item in allowed or []:
        item = str(item).strip()
        if not item:
            continue
        try:
            if "/" in item:
                if ip in ipaddress.ip_network(item, strict=False):
                    return True
            elif ip == ipaddress.ip_address(item):
                return True
        except ValueError:
            continue
    return False


def location_ok_for(user, client_ip):
    if user is None:
        return False
    if user.role in ("accountant", "super_admin"):
        return True
    store = getattr(user, "store", None)
    if store is None:
        return False
    return ip_allowed(client_ip, store.get_allowed_ips())
```

- [ ] **Step 4: config 開關**

`app/config.py` 的 `Config` 內（LOGIN_ 區塊附近）加：
```python
    # 地點閘（IP 白名單）：預設關；prod 設 true 才啟用。
    LOCATION_GATE_ENABLED = os.environ.get("LOCATION_GATE_ENABLED", "false").lower() == "true"
```

- [ ] **Step 5: 跑確認 pass** → `tests/test_location.py` 全綠。

- [ ] **Step 6: 全測試 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠。
```bash
git add app/security/location.py app/config.py tests/test_location.py
git commit -m "feat(location): ip_allowed/location_ok_for + LOCATION_GATE_ENABLED 開關"
```

---

## Task 3: `_location_gate` + verify 登入同步檢查

**Files:** Modify `app/auth/gates.py`、`app/auth/routes.py`；Test `tests/test_location_gate.py`（Create）

**Interfaces:** Consumes `location_ok_for`、`get_real_client_ip`、`current_user`、`is_seed_mode`、`_is_exempt`。

- [ ] **Step 1: 寫失敗測試**

`tests/test_location_gate.py`：
```python
import time
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models.user import User
from app.models.store import Store
from app.models.device import Device


class _GateCfg(TestConfig):
    LOCATION_GATE_ENABLED = True
    CLOUDFLARE_SHARED_SECRET = "cf"
    CLOUDFLARE_ORIGIN_VERIFY_HEADER = "X-Origin-Verify"


@pytest.fixture
def gapp():
    app = create_app(_GateCfg)
    with app.app_context():
        db.create_all()
        st = Store(name="A", code="A"); db.session.add(st); db.session.flush()
        st.set_allowed_ips(["203.0.113.9"])
        emp = User(name="e", role="employee", store_id=st.id); emp.set_password("111111")
        acc = User(name="a", role="accountant", store_id=None); acc.set_password("222222")
        sa = User(name="s", role="super_admin", store_id=None); sa.set_password("333333")
        db.session.add_all([emp, acc, sa])
        db.session.add(Device(client_uid="dev", is_approved=True, bound_user_id=sa.id))
        db.session.commit()
        ids = {"emp": emp.id, "acc": acc.id, "sa": sa.id}
    return app, ids


def _client(app, uid="dev", user_id=None, cf_ip="203.0.113.9"):
    c = app.test_client()
    c.set_cookie("device_uid", uid)
    if user_id:
        with c.session_transaction() as s:
            s["user_id"] = user_id
            s["_last_request_at"] = int(time.time())
    # 經 CF 的標頭讓 get_real_client_ip 採信 cf_ip
    c.environ_base = {}
    return c


def _hdr(cf_ip):
    return {"X-Origin-Verify": "cf", "CF-Connecting-IP": cf_ip}


def test_employee_blocked_off_site(gapp):
    app, ids = gapp
    c = _client(app, user_id=ids["emp"])
    r = c.get("/admin/users", headers=_hdr("9.9.9.9"))
    assert r.status_code == 403 and r.get_json()["status"] == "location_blocked"


def test_employee_allowed_on_site(gapp):
    app, ids = gapp
    c = _client(app, user_id=ids["emp"])
    r = c.get("/admin/users", headers=_hdr("203.0.113.9"))
    assert r.status_code != 403 or r.get_json().get("status") != "location_blocked"


def test_accountant_roams(gapp):
    app, ids = gapp
    c = _client(app, user_id=ids["acc"])
    r = c.get("/admin/users", headers=_hdr("9.9.9.9"))
    assert not (r.status_code == 403 and r.get_json().get("status") == "location_blocked")


def test_verify_employee_off_site_refused(monkeypatch, gapp):
    app, ids = gapp
    import numpy as np
    with app.app_context():
        emp = db.session.get(User, ids["emp"])
        emp.face_encoding = np.full(128, 0.0).tobytes(); db.session.commit()
    monkeypatch.setattr("app.auth.routes.encode_face_async", lambda *a, **k: np.full(128, 0.0))
    c = app.test_client(); c.set_cookie("device_uid", "dev")
    r = c.post("/auth/verify", json={"password": "111111", "face_image": "data:x"},
               headers=_hdr("9.9.9.9"))
    assert r.status_code == 403 and r.get_json()["status"] == "location_blocked"
    with c.session_transaction() as s:
        assert "user_id" not in s          # 未發 session


def test_gate_off_by_default_allows(app):
    # 預設 config（LOCATION_GATE_ENABLED False）→ 既有行為，不擋
    from app.config import TestConfig
    assert TestConfig.LOCATION_GATE_ENABLED is False
```
> 若 `get_real_client_ip`/CF 判斷的實際函式簽名與 `_hdr` 假設不符（例如需要不同標頭名），**以 `app/security/edge.py` 現況為準調整** `_GateCfg` 與 `_hdr`；核心＝「經 CF 帶 CF-Connecting-IP 時 gate 用該 IP 比對」。實作者讀 `edge.py` 對齊。

- [ ] **Step 2: 跑確認 fail** → 目前無地點閘，employee 非本店仍放行。

- [ ] **Step 3: 加 `_location_gate`（`app/auth/gates.py`）**

頂部 import：
```python
from flask import current_app
from app.auth.decorators import current_user
from app.security.edge import get_real_client_ip
from app.security.location import location_ok_for
```
`register_gates(app)` 內、`_idle_gate` 之後加：
```python
    @app.before_request
    def _location_gate():
        if not current_app.config.get("LOCATION_GATE_ENABLED"):
            return None
        path = request.path or ""
        if _is_exempt(path):
            return None
        if is_seed_mode():
            return None
        user = current_user()
        if user is None:
            return None
        if user.role in ("accountant", "super_admin"):
            return None
        if not location_ok_for(user, get_real_client_ip()):
            return jsonify(status="location_blocked", message="目前無法使用"), 403
        return None
```
> 排在 device/idle gate 之後（已知 user）。沿用既有 `_is_exempt`/`is_seed_mode`/`request`/`jsonify`（確認 import 已有）。

- [ ] **Step 4: verify 登入同步檢查（`app/auth/routes.py`）**

頂部 import：
```python
from app.security.edge import get_real_client_ip
from app.security.location import location_ok_for
```
`verify()` 內、`store_disabled` 檢查之後、`clear_attempts(key)` 之前加：
```python
    if current_app.config.get("LOCATION_GATE_ENABLED") and matched.role in ("employee", "manager"):
        if not location_ok_for(matched, get_real_client_ip()):
            # 非本店 IP：非認證失敗，不計鎖定；純 return 不發 session。
            return jsonify(status="location_blocked", message="目前無法使用"), 403
```

- [ ] **Step 5: 跑確認 pass** → `tests/test_location_gate.py` 全綠。

- [ ] **Step 6: 既有不回歸 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠（閘預設關，既有測試不受影響）。
```bash
git add app/auth/gates.py app/auth/routes.py tests/test_location_gate.py
git commit -m "feat(location): _location_gate + verify 登入同步檢查（非本店 employee/manager 擋）"
```

---

## Task 4: 店別 IP 維護端點

**Files:** Modify `app/admin/routes.py`；Test `tests/test_admin_store_ip.py`（Create）

**Interfaces:** Consumes `Store`、`get_real_client_ip`、`ipaddress`。

- [ ] **Step 1: 寫失敗測試**

`tests/test_admin_store_ip.py`（沿用既有 admin 測試的 `_login_as` 模式；super_admin 用已核准裝置 seed）：
```python
import time
from app.extensions import db
from app.models.user import User
from app.models.store import Store
from app.models.device import Device


def _login_as(app, uid_val, dev="devSA"):
    c = app.test_client(); c.set_cookie("device_uid", dev)
    with c.session_transaction() as s:
        s["user_id"] = uid_val; s["_last_request_at"] = int(time.time())
    return c


def _seed(app):
    with app.app_context():
        db.create_all()
        st = Store(name="A", code="A"); db.session.add(st); db.session.commit()
        sa = User(name="s", role="super_admin", store_id=None); sa.set_password("111111")
        mgr = User(name="m", role="manager", store_id=st.id); mgr.set_password("222222")
        db.session.add_all([sa, mgr]); db.session.commit()
        db.session.add(Device(client_uid="devSA", is_approved=True, bound_user_id=sa.id))
        db.session.commit()
        return {"sa": sa.id, "mgr": mgr.id, "store": st.id}


def test_set_allowed_ips_ok(app):
    ids = _seed(app)
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/stores/{ids['store']}/allowed-ips", json={"ips": ["1.2.3.4", "10.0.0.0/24"]})
    assert r.status_code == 200
    assert r.get_json()["allowed_ips"] == ["1.2.3.4", "10.0.0.0/24"]
    with app.app_context():
        assert db.session.get(Store, ids["store"]).get_allowed_ips() == ["1.2.3.4", "10.0.0.0/24"]


def test_set_allowed_ips_rejects_bad(app):
    ids = _seed(app)
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/stores/{ids['store']}/allowed-ips", json={"ips": ["not-an-ip"]})
    assert r.status_code == 400


def test_add_current_appends_dedup(app):
    ids = _seed(app)
    c = _login_as(app, ids["sa"])
    hdr = {"X-Origin-Verify": "cf", "CF-Connecting-IP": "203.0.113.50"}
    # 需 CF 信任：測試 config 若無 CF secret，get_real_client_ip 退 remote_addr；
    # 實作者依 edge.py 對齊此測試（核心＝抓當下真實 IP 追加、去重）。
    r = c.post(f"/admin/stores/{ids['store']}/allowed-ips/add-current", headers=hdr)
    assert r.status_code == 200
    first = r.get_json()["allowed_ips"]
    r2 = c.post(f"/admin/stores/{ids['store']}/allowed-ips/add-current", headers=hdr)
    assert r2.get_json()["allowed_ips"] == first     # 去重、不重複追加


def test_allowed_ips_forbidden_for_manager(app):
    ids = _seed(app)
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/stores/{ids['store']}/allowed-ips", json={"ips": ["1.2.3.4"]})
    assert r.status_code == 403


def test_list_stores_includes_allowed_ips(app):
    ids = _seed(app)
    with app.app_context():
        db.session.get(Store, ids["store"]).set_allowed_ips(["1.2.3.4"]); db.session.commit()
    c = _login_as(app, ids["sa"])
    r = c.get("/admin/stores")
    row = [x for x in r.get_json()["stores"] if x["id"] == ids["store"]][0]
    assert row["allowed_ips"] == ["1.2.3.4"]
```
> `test_add_current_appends_dedup` 的 CF 標頭與測試 config 需對齊 `app/security/edge.py`（`get_real_client_ip` 只在確認來自 CF 時採信 CF-Connecting-IP，否則退 remote_addr）。實作者依 edge.py 現況調整 config/標頭，核心斷言＝追加去重。

- [ ] **Step 2: 跑確認 fail** → 端點未定義；GET stores 無 allowed_ips。

- [ ] **Step 3: 加端點 + GET stores 加欄位（`app/admin/routes.py`）**

頂部 import：`import ipaddress`、`from app.security.edge import get_real_client_ip`（若未 import）。
`list_stores` 序列化每店字典加：`"allowed_ips": s.get_allowed_ips(),`。
檔尾加：
```python
def _valid_ip_or_cidr(s):
    try:
        if "/" in s:
            ipaddress.ip_network(s, strict=False)
        else:
            ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


@admin_bp.post("/stores/<int:store_id>/allowed-ips")
@role_required("super_admin")
def set_store_allowed_ips(store_id):
    store = db.session.get(Store, store_id)
    if store is None:
        return jsonify(status="error", message="store not found"), 404
    data = request.get_json(silent=True) or {}
    ips = data.get("ips")
    if not isinstance(ips, list):
        return jsonify(status="error", message="ips must be a list"), 400
    cleaned = []
    for item in ips:
        item = str(item).strip()
        if not item:
            continue
        if not _valid_ip_or_cidr(item):
            return jsonify(status="error", message=f"invalid ip/cidr: {item}"), 400
        if item not in cleaned:
            cleaned.append(item)
    store.set_allowed_ips(cleaned)
    db.session.commit()
    return jsonify(status="ok", allowed_ips=store.get_allowed_ips())


@admin_bp.post("/stores/<int:store_id>/allowed-ips/add-current")
@role_required("super_admin")
def add_current_store_ip(store_id):
    store = db.session.get(Store, store_id)
    if store is None:
        return jsonify(status="error", message="store not found"), 404
    ip = (get_real_client_ip() or "").strip()
    if not _valid_ip_or_cidr(ip):
        return jsonify(status="error", message="無法取得目前有效 IP"), 400
    cur = store.get_allowed_ips()
    if ip not in cur:
        cur.append(ip)
        store.set_allowed_ips(cur)
        db.session.commit()
    return jsonify(status="ok", allowed_ips=store.get_allowed_ips(), added=ip)
```

- [ ] **Step 4: 跑確認 pass** → `tests/test_admin_store_ip.py` 全綠。

- [ ] **Step 5: 全測試 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠。
```bash
git add app/admin/routes.py tests/test_admin_store_ip.py
git commit -m "feat(location): 店別 allowed-ips 維護端點（設整組/一鍵追加）+ GET stores 加欄位"
```

---

## Task 5: 前端店別 IP 維護 UI + 友善擋畫面

**Files:** Modify `app/static/js/admin_api.js`、`app/static/js/super_stores_mobile.js`、桌面店別 render（`admin.js` 相關）、通用回應處理處

- [ ] **Step 1: admin_api.js 加方法**

`app/static/js/admin_api.js` 加：
```javascript
  setStoreAllowedIps: (id, ips) => req('POST', `/admin/stores/${id}/allowed-ips`, { ips }),
  addCurrentStoreIp: (id) => req('POST', `/admin/stores/${id}/allowed-ips/add-current`),
```

- [ ] **Step 2: 店別管理 UI（`super_stores_mobile.js` + 桌面對應）**

**先讀 `app/static/js/super_stores_mobile.js` 現況**（店卡片渲染/事件綁定結構），比照既有欄位在每店卡片加：
- 顯示 `store.allowed_ips`（來自 `GET /admin/stores`，Task 4 已加）——清單或以逗號 join 顯示；空時顯示「未設定（該店員工/主管將被擋）」。
- 一個文字輸入（逗號分隔 IP/CIDR）+「儲存」→ `api.setStoreAllowedIps(id, 解析出的陣列)`；成功重載店清單 + 提示。
- **[把目前這條網路設為本店 IP]** 鈕 → `api.addCurrentStoreIp(id)` → 成功重載 + 提示「已加入目前 IP：<added>」；失敗顯示 message。
> UI class/結構沿用該檔既有店卡片模式（grep 對齊），不新造樣式系統。桌面店別（`admin.js` 的 stores tab / 對應 render）同樣加，或至少手機殼先落地（實作者依現況；兩者共用則一次到位）。

- [ ] **Step 3: 友善擋畫面（通用回應處理）**

**先讀通用 fetch 回應處理**（`admin_api.js` 的 `req()` 或 `app.js`/各 app 對 403 的處理）。加：任何 API 回 `status:"location_blocked"`（403）時，顯示全屏友善畫面「目前無法使用」（不揭露原因）並清 session 回登入。登入頁 `verify` 回 `location_blocked` 時，登入畫面顯示「目前無法使用」。
> 實作者依現有錯誤處理機制對齊（例如既有 `session_expired`/`device_not_approved` 是怎麼處理的，比照加 `location_blocked` 分支）。grep `session_expired`/`device_not_approved` 找既有全域處理點。

- [ ] **Step 4: 前後端測試 + 手動 QA + commit**

Run: `node --test tests/js/*.mjs` → 全綠；`.venv/bin/python -m pytest -q` → 全綠。
> 手動 QA（需 CF/prod-like 或本機模擬 `LOCATION_GATE_ENABLED=True` + 假 CF 標頭）：super_admin 店別管理設 IP / 一鍵設 IP；employee 從非本店 IP 被擋見「目前無法使用」；accountant 到處可用。
```bash
git add app/static/js/admin_api.js app/static/js/super_stores_mobile.js app/static/js/admin.js
git commit -m "feat(location): 前端店別 IP 維護 UI + 一鍵設 IP + location_blocked 友善擋畫面"
```

---

## Self-Review（對照 spec）
- 資料模型 `allowed_ips` + helper + migration：Task 1 ✔。
- `ip_allowed`/`location_ok_for` + `LOCATION_GATE_ENABLED`：Task 2 ✔。
- `_location_gate`（device/idle 後、豁免角色、fail-closed）+ verify 同步檢查（不計鎖定）：Task 3 ✔。
- 維護端點（set/add-current，super_admin）+ GET stores 加欄位：Task 4 ✔。
- 前端維護 UI + 一鍵 + 友善擋畫面「目前無法使用」：Task 5 ✔。
- **Placeholder scan**：Task 3/4 測試的 CF 標頭「依 edge.py 對齊」屬既有模組對齊（非空白）；前端 Task 5 「grep 對齊既有結構」屬既有模式對齊。
- **Type consistency**：`ip_allowed(ip,list)->bool`、`location_ok_for(user,ip)->bool`、`get_allowed_ips()->list`、`set_allowed_ips(list)`、端點回 `allowed_ips` 陣列，跨 task 一致；`location_blocked` 狀態碼前後端一致。
- **fail-closed**：`ip_allowed([])→False`、`location_ok_for` 無 store→False，一致實現「未設即擋」。
