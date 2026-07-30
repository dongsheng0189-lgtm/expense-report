from app.extensions import db
from app.models.user import User
from app.models.store import Store
from app.models.device import Device


def _login_as(app, user_id):
    c = app.test_client()
    c.set_cookie("device_uid", "devA")
    with c.session_transaction() as s:
        s["user_id"] = user_id
        import time; s["_last_request_at"] = int(time.time())
    return c


def _base(app):
    with app.app_context():
        db.create_all()
        a = Store(name="A店", code="A"); db.session.add(a); db.session.commit()
        sa = User(name="業主", role="super_admin"); sa.set_password("111111")
        db.session.add(sa)
        db.session.add(Device(client_uid="devA", store_id=a.id, is_approved=True))
        db.session.commit()
        return {"a": a.id, "sa": sa.id}


def test_create_accountant_has_no_store_even_if_provided(app):
    ids = _base(app)
    c = _login_as(app, ids["sa"])
    r = c.post("/admin/users", json={"name": "會計", "password": "123456",
                                     "role": "accountant", "store_id": ids["a"]})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        u = User.query.filter_by(name="會計").one()
        assert u.role == "accountant" and u.store_id is None


def test_create_super_admin_has_no_store(app):
    ids = _base(app)
    c = _login_as(app, ids["sa"])
    r = c.post("/admin/users", json={"name": "經理二", "password": "123456",
                                     "role": "super_admin", "store_id": ids["a"]})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        assert User.query.filter_by(name="經理二").one().store_id is None


def test_create_employee_without_store_400(app):
    ids = _base(app)
    c = _login_as(app, ids["sa"])
    r = c.post("/admin/users", json={"name": "員工", "password": "123456", "role": "employee"})
    assert r.status_code == 400
    assert r.get_json()["message"] == "store required"


def test_set_role_to_accountant_clears_store(app):
    ids = _base(app)
    with app.app_context():
        emp = User(name="小明", role="employee", store_id=ids["a"]); emp.set_password("123456")
        db.session.add(emp); db.session.commit()
        emp_id = emp.id
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/users/{emp_id}/role", json={"role": "accountant"})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        u = db.session.get(User, emp_id)
        assert u.role == "accountant" and u.store_id is None


def test_manager_create_non_employee_stays_403(app):
    ids = _base(app)
    with app.app_context():
        mgr = User(name="店長", role="manager", store_id=ids["a"]); mgr.set_password("222222")
        db.session.add(mgr)
        db.session.add(Device(client_uid="devMgr", store_id=ids["a"], is_approved=True))
        db.session.commit()
        mgr_id = mgr.id
    c = app.test_client(); c.set_cookie("device_uid", "devMgr")
    with c.session_transaction() as s:
        s["user_id"] = mgr_id
        import time; s["_last_request_at"] = int(time.time())
    r = c.post("/admin/users", json={"name": "想當主管", "password": "123456", "role": "manager"})
    assert r.status_code == 403
    assert r.get_json()["message"] == "forbidden"


def test_approve_device_create_accountant_no_store(app):
    ids = _base(app)
    with app.app_context():
        pend = Device(client_uid="devPend", store_id=None, is_approved=False)
        db.session.add(pend); db.session.commit()
        pend_id = pend.id
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/devices/{pend_id}/approve",
               json={"new_user": {"name": "會計A", "password": "123456", "role": "accountant"}})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        u = User.query.filter_by(name="會計A").one()
        assert u.role == "accountant" and u.store_id is None
        d = db.session.get(Device, pend_id)
        assert d.is_approved is True and d.store_id is None


def test_approve_device_create_employee_requires_store(app):
    ids = _base(app)
    with app.app_context():
        pend = Device(client_uid="devPend2", store_id=None, is_approved=False)
        db.session.add(pend); db.session.commit()
        pend_id = pend.id
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/devices/{pend_id}/approve",
               json={"new_user": {"name": "員工A", "password": "123456", "role": "employee"}})
    assert r.status_code == 400
