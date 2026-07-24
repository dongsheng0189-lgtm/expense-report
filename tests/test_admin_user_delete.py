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


def test_delete_404_when_missing(app):
    ids = _seed(app)
    c = _login_as(app, ids["sa"])
    assert c.post("/admin/users/999999/delete").status_code == 404


def test_delete_idempotent_keeps_timestamp(app):
    ids = _seed(app)
    c = _login_as(app, ids["sa"])
    assert c.post(f"/admin/users/{ids['emp']}/delete").status_code == 200
    with app.app_context():
        from app.models.user import User
        first = db.session.get(User, ids["emp"]).deleted_at
    assert c.post(f"/admin/users/{ids['emp']}/delete").status_code == 200
    with app.app_context():
        from app.models.user import User
        assert db.session.get(User, ids["emp"]).deleted_at == first  # 不重設時間


def test_super_admin_can_delete_non_last_super_admin(app):
    ids = _seed(app)
    with app.app_context():
        sa2 = User(name="老闆二", role="super_admin", store_id=None); sa2.set_password("555555")
        db.session.add(sa2); db.session.commit()
        sa2_id = sa2.id
    c = _login_as(app, ids["sa"])
    assert c.post(f"/admin/users/{sa2_id}/delete").status_code == 200  # 非最後一位 → 可刪


def test_creator_name_marked_left_after_delete(app):
    # 實作對齊：專案內沒有 `GET /expenses?store_id=` 這種店範圍清單端點
    # （/expenses/pending 只回「本人」自己的暫存單）。改用實際存在、同樣會帶
    # created_by_name（經 serialize_expense）的店範圍清單 `/audit/pending`
    # （manager/super_admin 專用，query 帶 store_id），核心斷言不變：
    # 已軟刪建立者的 created_by_name 帶「（已離職）」。
    from datetime import date
    from decimal import Decimal
    from app.models.expense import Expense
    ids = _seed(app)
    now = datetime.now(timezone.utc)
    with app.app_context():
        e = Expense(store_id=ids["store"], created_by=ids["emp"], status="submitted",
                    created_at=now, business_date=date(2026, 7, 24),
                    amount=Decimal("100"), submitted_at=now)
        db.session.add(e); db.session.commit()
    # 軟刪該建立者
    _login_as(app, ids["sa"]).post(f"/admin/users/{ids['emp']}/delete")
    # 稽核清單（會回 created_by_name）應帶「（已離職）」
    c = _login_as(app, ids["sa"])
    r = c.get(f"/audit/pending?store_id={ids['store']}")
    assert r.status_code == 200
    names = [it.get("created_by_name")
             for g in r.get_json().get("groups", [])
             for it in g.get("items", [])]
    assert any(n and "（已離職）" in n for n in names)
