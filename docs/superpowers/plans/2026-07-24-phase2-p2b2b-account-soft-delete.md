# Phase 2 P2-b②-B：帳號軟刪除 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 帳號可「刪除」（員工離職/異動）——採軟刪除：帳號列保留、標記刪除時間、不能登入、從管理清單消失、歷史記錄姓名標「（已離職）」。開放主管+經理。

**Architecture:** `User` 加 `deleted_at` 欄（migration）。新端點 `POST /admin/users/<id>/delete`（軟刪：設 `deleted_at`+`active=False`），守門同停用（自己/最後經理/`_manages`）。`GET /admin/users` 與登入候選排除已刪。歷史序列化的 user_id→姓名 map 一律改用 `display_name(u)` 加「（已離職）」後綴。前端帳號列加「刪除」鈕（主管+經理共用 `admin_accounts.js`）。

**Tech Stack:** Flask、SQLAlchemy、alembic、pytest。無新第三方套件。

## Global Constraints
- **軟刪除**：`deleted_at` 非 None = 已離職；同時設 `active=False`（所有既有 `active=True` 過濾同時排除）。**不硬刪**（外鍵 `expense.created_by`/`audit_log.actor_user_id`/`handover.closed_by` 皆 NOT NULL）。
- **權限**：`POST /admin/users/<id>/delete` 為 `@role_required("manager","super_admin")` + `_manages(actor, target)`（主管只能刪本店 employee）。
- **守門**（與 `set_user_active` 一致）：不能刪自己、不能刪最後一位在職 super_admin。
- **時間**：`deleted_at` naive `db.DateTime`，寫入 `datetime.now(timezone.utc)`（與 `User.created_at` 慣例一致）。
- **已離職標記**：只在「建立 user_id→顯示名 map」處注入 `display_name`；不改各 serializer 內部。
- 每 task 結尾 `.venv/bin/python -m pytest -q` 全綠（基準 586，只增不減）。

## File Structure
| 檔案 | 動作 | 責任 |
|---|---|---|
| `app/models/user.py` | Modify | 加 `deleted_at` 欄 + `display_name(user)` helper。 |
| `migrations/versions/xxxx_*.py` | Create（flask db migrate 產） | users 加 `deleted_at`。 |
| `app/admin/routes.py` | Modify | 加 `POST /users/<id>/delete`；`list_users` 加 deleted 過濾。 |
| `app/auth/routes.py` | Modify | `_candidate_users` 加 deleted 過濾（縱深防禦）。 |
| `app/audit/routes.py`、`app/expenses/routes.py`、`app/reconcile/routes.py` | Modify | 6 處 name map 改 `display_name(u)`。 |
| `app/static/js/admin_accounts.js`、`app/static/js/admin_api.js` | Modify | 帳號列加刪除鈕 + api 方法。 |
| `tests/test_admin_user_delete.py` | Create | 軟刪/守門/清單排除/登入擋/已離職標記 TDD。 |

**Interfaces（供後續）**：`display_name(user)->str`（`app/models/user.py`）；`POST /admin/users/<id>/delete`→`{status:"ok"}`。

---

## Task 1: `deleted_at` 欄 + `display_name` helper + migration

**Files:**
- Modify: `app/models/user.py`
- Create: migration
- Test: `tests/test_admin_user_delete.py`（Create，先測 helper）

- [ ] **Step 1: 寫失敗測試（helper）**

`tests/test_admin_user_delete.py`：
```python
from datetime import datetime, timezone
from app.extensions import db
from app.models.user import User, display_name
from app.models.store import Store
from app.models.device import Device


def test_display_name_marks_deleted():
    u = User(name="小明", role="employee")
    assert display_name(u) == "小明"
    u.deleted_at = datetime.now(timezone.utc)
    assert display_name(u) == "小明（已離職）"
```

- [ ] **Step 2: 跑確認 fail**

Run: `.venv/bin/python -m pytest tests/test_admin_user_delete.py::test_display_name_marks_deleted -q`
Expected: FAIL（`display_name` 未定義）。

- [ ] **Step 3: 改 `app/models/user.py`**

`User` 類別內（`created_at` 欄後）加：
```python
    deleted_at = db.Column(db.DateTime, nullable=True)  # 非 None = 已軟刪除（已離職）
```
檔尾（class 外）加：
```python
def display_name(user):
    """歷史記錄顯示用姓名；已軟刪除者標「（已離職）」。"""
    if user is None:
        return ""
    return f"{user.name}（已離職）" if user.deleted_at is not None else user.name
```

- [ ] **Step 4: 跑確認 pass**

Run: `.venv/bin/python -m pytest tests/test_admin_user_delete.py::test_display_name_marks_deleted -q`
Expected: PASS。

- [ ] **Step 5: 產 migration + upgrade**

```bash
cd ~/project/report; set -a; . ./.env 2>/dev/null; set +a; export FLASK_APP=wsgi.py SECRET_KEY=${SECRET_KEY:-dev}
.venv/bin/python -m flask db migrate -m "add users.deleted_at (soft delete)"
.venv/bin/python -m flask db upgrade
```
> 檢查產出 migration：只 `add_column('users', deleted_at)`，無夾帶無關 diff。若 autogenerate 夾帶（如 expenses drift）手動清乾淨只留 deleted_at。

- [ ] **Step 6: 全測試 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠。
```bash
git add app/models/user.py migrations/versions/
git commit -m "feat(account): User.deleted_at 欄 + display_name helper + migration"
```

---

## Task 2: 軟刪除端點 + 清單/登入排除 + 守門

**Files:**
- Modify: `app/admin/routes.py`（加 delete 端點；`list_users` 加過濾）
- Modify: `app/auth/routes.py`（`_candidate_users` 加過濾）
- Test: `tests/test_admin_user_delete.py`（append）

**Interfaces:**
- Consumes: `User`、`_manages`、`current_user`、`db`。
- Produces: `POST /admin/users/<id>/delete`。

- [ ] **Step 1: 寫失敗測試**

`tests/test_admin_user_delete.py` append（沿用 test_admin_lists.py 的 `_login_as` 模式）：
```python
import time


def _login_as(app, user_id, uid="devSA"):
    c = app.test_client()
    c.set_cookie("device_uid", uid)
    with c.session_transaction() as s:
        s["user_id"] = user_id
        s["_last_request_at"] = int(time.time())
    return c


def _seed(app):
    with app.app_context():
        db.create_all()
        st = Store(name="A店", code="A"); db.session.add(st); db.session.commit()
        sa = User(name="老闆", role="super_admin", store_id=None); sa.set_password("111111")
        mgr = User(name="店長", role="manager", store_id=st.id); mgr.set_password("222222")
        emp = User(name="小明", role="employee", store_id=st.id); emp.set_password("333333")
        db.session.add_all([sa, mgr, emp]); db.session.commit()
        db.session.add(Device(client_uid="devSA", is_approved=True, bound_user_id=sa.id))
        db.session.commit()
        return {"sa": sa.id, "mgr": mgr.id, "emp": emp.id, "store": st.id}


def test_delete_sets_deleted_and_inactive(app):
    ids = _seed(app)
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/users/{ids['emp']}/delete")
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    with app.app_context():
        u = db.session.get(User, ids["emp"])
        assert u.deleted_at is not None and u.active is False


def test_deleted_excluded_from_list(app):
    ids = _seed(app)
    c = _login_as(app, ids["sa"])
    c.post(f"/admin/users/{ids['emp']}/delete")
    r = c.get("/admin/users")
    got = [u["id"] for u in r.get_json()["users"]]
    assert ids["emp"] not in got and ids["mgr"] in got


def test_deleted_cannot_login(app, monkeypatch):
    ids = _seed(app)
    _login_as(app, ids["sa"]).post(f"/admin/users/{ids['emp']}/delete")
    # 軟刪後該帳號 PIN 不再是登入候選
    c = app.test_client(); c.set_cookie("device_uid", "devSA")
    r = c.post("/auth/verify", json={"password": "333333", "face_image": "data:x"})
    assert r.get_json()["status"] == "wrong_password"


def test_cannot_delete_self(app):
    ids = _seed(app)
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/users/{ids['sa']}/delete")
    assert r.status_code == 400


def test_manager_can_delete_own_employee_not_others(app):
    ids = _seed(app)
    with app.app_context():
        other = Store(name="B店", code="B"); db.session.add(other); db.session.commit()
        bemp = User(name="他店員工", role="employee", store_id=other.id); bemp.set_password("444444")
        db.session.add(bemp); db.session.commit()
        bemp_id = bemp.id
        db.session.add(Device(client_uid="devMgr", store_id=ids["store"], is_approved=True))
        db.session.commit()
    c = _login_as(app, ids["mgr"], uid="devMgr")
    assert c.post(f"/admin/users/{ids['emp']}/delete").status_code == 200      # 本店員工可刪
    assert c.post(f"/admin/users/{bemp_id}/delete").status_code == 403         # 他店員工不可
    assert c.post(f"/admin/users/{ids['sa']}/delete").status_code == 403       # 經理不可刪
```

- [ ] **Step 2: 跑確認 fail**

Run: `.venv/bin/python -m pytest tests/test_admin_user_delete.py -q`
Expected: FAIL（端點未定義；且 list/login 尚未排除）。

- [ ] **Step 3: 加 delete 端點（`app/admin/routes.py`）**

頂部 import 補：`from datetime import datetime, timezone`（若 Plan A 已加則略）。檔尾加：
```python
@admin_bp.post("/users/<int:user_id>/delete")
@role_required("manager", "super_admin")
def delete_user(user_id):
    target = db.session.get(User, user_id)
    if target is None:
        return jsonify(status="error", message="user not found"), 404
    actor = current_user()
    if target.id == actor.id:
        return jsonify(status="error", message="cannot delete self"), 400
    if not _manages(actor, target):
        return jsonify(status="error", message="forbidden"), 403
    if target.role == "super_admin":
        others = User.query.filter(
            User.role == "super_admin", User.active.is_(True), User.id != target.id,
        ).count()
        if others == 0:
            return jsonify(status="error", message="cannot delete last super_admin"), 400
    if target.deleted_at is None:
        target.deleted_at = datetime.now(timezone.utc)
        target.active = False
        db.session.commit()
    return jsonify(status="ok")
```

- [ ] **Step 4: `list_users` 排除已刪（`app/admin/routes.py`）**

把 `list_users` 的 `q = User.query` 改為：
```python
    q = User.query.filter(User.deleted_at.is_(None))
```

- [ ] **Step 5: 登入候選排除已刪（`app/auth/routes.py`）**

`_candidate_users`（約 routes.py:89-94）的：
```python
    return User.query.filter_by(active=True).all()
```
改為（縱深防禦；軟刪已 active=False，此為雙保險）：
```python
    return User.query.filter(User.active.is_(True), User.deleted_at.is_(None)).all()
```

- [ ] **Step 6: 跑確認 pass**

Run: `.venv/bin/python -m pytest tests/test_admin_user_delete.py -q`
Expected: 全 passed。

- [ ] **Step 7: 全測試 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠。
```bash
git add app/admin/routes.py app/auth/routes.py tests/test_admin_user_delete.py
git commit -m "feat(account): 軟刪除端點 + 清單/登入排除 + 守門"
```

---

## Task 3: 歷史記錄「已離職」標記

**Files:**
- Modify: `app/audit/routes.py`、`app/expenses/routes.py`、`app/reconcile/routes.py`
- Test: `tests/test_admin_user_delete.py`（append）

**Interfaces:**
- Consumes: `display_name`（Task 1）。

- [ ] **Step 1: 寫失敗測試**

`tests/test_admin_user_delete.py` append（用報帳清單驗建立者姓名帶已離職）：
```python
def test_creator_name_marked_left_after_delete(app):
    from app.models.expense import Expense
    ids = _seed(app)
    with app.app_context():
        e = Expense(store_id=ids["store"], created_by=ids["emp"], amount=100,
                    business_date="2026-07-24")
        db.session.add(e); db.session.commit()
    # 軟刪該建立者
    _login_as(app, ids["sa"]).post(f"/admin/users/{ids['emp']}/delete")
    # 報帳清單（會回 created_by_name）應帶「（已離職）」
    c = _login_as(app, ids["sa"])
    r = c.get(f"/expenses?store_id={ids['store']}")
    assert r.status_code == 200
    names = [x.get("created_by_name") for x in r.get_json().get("expenses", [])]
    assert any(n and "（已離職）" in n for n in names)
```
> **實作對齊**：`Expense` 建構欄位/`GET /expenses` query 參數需對齊該專案既有簽名（實作者讀 `app/models/expense.py`、`app/expenses/routes.py` 現況調整此測試的 seed 與 URL；核心斷言＝已刪建立者的 `created_by_name` 帶「（已離職）」不變）。

- [ ] **Step 2: 跑確認 fail**

Run: `.venv/bin/python -m pytest tests/test_admin_user_delete.py::test_creator_name_marked_left_after_delete -q`
Expected: FAIL（name map 仍用 `u.name`）。

- [ ] **Step 3: 6 處 name map 改 `display_name`**

在下列每處，把 `{u.id: u.name for u in User.query.filter(User.id.in_(uids)).all()}` 的 value `u.name` 改為 `display_name(u)`，並在各檔 import `display_name`：
- `app/audit/routes.py:89`、`app/audit/routes.py:393`
- `app/expenses/routes.py:80`、`app/expenses/routes.py:94`、`app/expenses/routes.py:131`
- `app/reconcile/routes.py:29`

各檔頂部加：`from app.models.user import display_name`（若已 import User 則合併：`from app.models.user import User, display_name`）。範例（audit/routes.py:89）：
```python
    names = {u.id: display_name(u) for u in User.query.filter(User.id.in_(uids)).all()} if uids else {}
```
> 這些 map 已被 `serialize_expense`/`serialize_audit_item`/`serialize_reconcile_item` 消費（`created_by_name`/`audited_by_name`/`last_modified_by_name` 等），改 value 即全面生效，無需動 serializer。

- [ ] **Step 4: 跑確認 pass**

Run: `.venv/bin/python -m pytest tests/test_admin_user_delete.py -q` → 全綠。

- [ ] **Step 5: 既有測試不回歸 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠（既有稽核/報帳/對帳測試若斷言姓名精確值，因加後綴而需更新——實測若壞，該測試斷言的是「未離職者」姓名故不應壞；若壞回報）。
```bash
git add app/audit/routes.py app/expenses/routes.py app/reconcile/routes.py tests/test_admin_user_delete.py
git commit -m "feat(account): 歷史記錄已離職者姓名標「（已離職）」"
```

---

## Task 4: 前端帳號列刪除鈕

**Files:**
- Modify: `app/static/js/admin_accounts.js`、`app/static/js/admin_api.js`

- [ ] **Step 1: admin_api.js 加方法**

`app/static/js/admin_api.js` 的 api 物件內（`setActive` 附近）加：
```javascript
  deleteUser: (id) => req('POST', `/admin/users/${id}/delete`),
```

- [ ] **Step 2: admin_accounts.js 帳號列加刪除鈕**

在既有列按鈕群（`app/static/js/admin_accounts.js` 約 68-70 行的 `data-act="active"` 鈕後）加：
```javascript
            <button class="wk-btn wk-btn-danger-soft" data-act="delete" type="button">刪除</button>
```
並在既有事件綁定區（約 87-88 行 active 綁定後）加：
```javascript
      tr.querySelector('[data-act="delete"]').addEventListener('click', () => deleteUser(uid));
```
在 `toggleActive` 附近加函式：
```javascript
  async function deleteUser(uid) {
    if (!confirm('確定刪除此帳號？（歷史記錄會保留並標「已離職」，帳號將無法登入且從清單移除）')) return;
    const { status, data } = await api.deleteUser(uid);
    if (status === 200 && data.status === 'ok') { await loadList(); setMsg('已刪除', true); }
    else if (status === 400) setMsg(data.message === 'cannot delete self' ? '不能刪除自己'
      : data.message === 'cannot delete last super_admin' ? '不能刪除最後一位經理' : '無法刪除', false);
    else if (status === 403) setMsg('沒有權限刪除此帳號', false);
    else setMsg('刪除失敗', false);
  }
```
> `loadList`/`setMsg`/`confirm` 沿用該檔既有函式（`toggleActive` 已用 `loadList`/`setMsg`）。主管端 `manager_app.js` 共用 `renderAccounts`，故自動取得此鈕；主管清單只列本店員工、後端 `_manages` 守門，範圍自動正確。

- [ ] **Step 3: 前端測試 + 手動 QA + commit**

Run: `node --test tests/js/*.mjs` → 全綠（本 task 無新純邏輯，確保未破壞既有）。
> 手動 QA：經理/主管登入 → 帳號 tab → 某員工列有「刪除」鈕 → 確認後該列消失、無法再以其登入；主管看不到別店/經理的可刪對象（後端擋）。
```bash
git add app/static/js/admin_accounts.js app/static/js/admin_api.js
git commit -m "feat(account): 帳號列刪除鈕（軟刪除，主管+經理共用）"
```

---

## Self-Review（對照 spec §功能 B）
- B.1 `deleted_at` + migration：Task 1 ✔。`display_name` helper：Task 1 ✔。
- B.2 delete 端點 + 守門（自己/最後經理/`_manages`）：Task 2 ✔。`GET /admin/users` 排除：Task 2 Step 4 ✔。登入排除：Task 2 Step 5 ✔。
- B.3 已離職標記（6 處 name map）：Task 3 ✔。
- B.4 前端刪除鈕（主管+經理共用）：Task 4 ✔。
- **Placeholder scan**：Task 3 測試 seed 標注「對齊 Expense/GET expenses 既有簽名」——屬既有 API 對齊（非空白），核心斷言明確。
- **Type consistency**：`display_name(user)->str` 跨 Task 1/3 一致；`api.deleteUser(id)` 與端點 `POST /admin/users/<id>/delete` 一致；守門訊息字串（`cannot delete self`/`cannot delete last super_admin`/`forbidden`）後端與前端對應一致。
