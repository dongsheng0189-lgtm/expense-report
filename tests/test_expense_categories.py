import time
from app.extensions import db
from app.models import Store, User, Device, Category


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A店", code="A"); db.session.add(s); db.session.commit()
        u = User(name="員工A", role="employee", store_id=s.id); u.set_password("0000")
        dev = Device(client_uid="devEmp", store_id=s.id, is_approved=True)
        p = Category(name="廚房支出", level=1, sort=1)
        db.session.add_all([u, dev, p]); db.session.commit()
        c1 = Category(name="食材", level=2, parent_id=p.id, sort=1)
        c2 = Category(name="中廚物料", level=2, parent_id=p.id, sort=2)
        inactive = Category(name="停用項", level=2, parent_id=p.id, sort=3, active=False)
        db.session.add_all([c1, c2, inactive]); db.session.commit()
        return s.id, u.id


def _client(app, user_id):
    c = app.test_client(); c.set_cookie("device_uid", "devEmp")
    with c.session_transaction() as sess:
        sess["user_id"] = user_id; sess["_last_request_at"] = int(time.time())
    return c


def test_categories_tree(app):
    sid, uid = _seed(app)
    c = _client(app, uid)
    body = c.get("/expenses/categories").get_json()
    assert body["status"] == "ok"
    assert len(body["categories"]) == 1
    grp = body["categories"][0]
    assert grp["name"] == "廚房支出"
    names = [i["name"] for i in grp["items"]]
    assert names == ["食材", "中廚物料"]        # 依 sort、排除停用


def test_categories_requires_login(app):
    _seed(app)
    c = app.test_client(); c.set_cookie("device_uid", "devEmp")
    assert c.get("/expenses/categories").status_code == 401


# ---------- ③ 「神秘彩金」「公關費」會計專用（spec 2026-07-31-accountant-
# reconcile-adjustments-design.md 問題③）：非會計角色的分類選單濾掉這兩項。----------

def _seed_accountant_only(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A店", code="A"); db.session.add(s); db.session.commit()
        emp = User(name="員工A", role="employee", store_id=s.id); emp.set_password("0000")
        mgr = User(name="主管A", role="manager", store_id=s.id); mgr.set_password("0000")
        acct = User(name="會計", role="accountant")  # 跨店角色，不吃 store_id
        acct.set_password("0000")
        dev = Device(client_uid="devEmp", store_id=s.id, is_approved=True)
        p = Category(name="其他費用", level=1, sort=1)
        db.session.add_all([emp, mgr, acct, dev, p]); db.session.commit()
        secret = Category(name="神秘彩金", level=2, parent_id=p.id, sort=1)
        pr = Category(name="公關費", level=2, parent_id=p.id, sort=2)
        misc = Category(name="誤差", level=2, parent_id=p.id, sort=3)
        db.session.add_all([secret, pr, misc]); db.session.commit()
        return {"employee_id": emp.id, "manager_id": mgr.id, "accountant_id": acct.id}


def _client_for(app, user_id, with_device=True):
    c = app.test_client()
    if with_device:
        c.set_cookie("device_uid", "devEmp")
    with c.session_transaction() as sess:
        sess["user_id"] = user_id; sess["_last_request_at"] = int(time.time())
    return c


def _other_expense_items(body):
    grp = next(g for g in body["categories"] if g["name"] == "其他費用")
    return [i["name"] for i in grp["items"]]


def test_categories_hides_accountant_only_for_employee(app):
    ids = _seed_accountant_only(app)
    c = _client_for(app, ids["employee_id"])
    body = c.get("/expenses/categories").get_json()
    names = _other_expense_items(body)
    assert "神秘彩金" not in names
    assert "公關費" not in names
    assert "誤差" in names        # 一般項目不受影響


def test_categories_hides_accountant_only_for_manager(app):
    ids = _seed_accountant_only(app)
    c = _client_for(app, ids["manager_id"])
    body = c.get("/expenses/categories").get_json()
    names = _other_expense_items(body)
    assert "神秘彩金" not in names
    assert "公關費" not in names


def test_categories_shows_accountant_only_for_accountant(app):
    ids = _seed_accountant_only(app)
    c = _client_for(app, ids["accountant_id"], with_device=False)
    body = c.get("/expenses/categories").get_json()
    names = _other_expense_items(body)
    assert "神秘彩金" in names
    assert "公關費" in names
    assert "誤差" in names
