import time
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense, Handover


def _client(app, uid):
    c = app.test_client()
    c.set_cookie("device_uid", "dev1")
    with c.session_transaction() as sess:
        sess["user_id"] = uid
        sess["_last_request_at"] = int(time.time())
    return c


def _seed_two_employees(app):
    """本店兩位員工（共用手機輪班）各送一張單，皆非主管自建。"""
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        a = User(name="a", role="employee", store_id=s.id); a.set_password("1234")
        b = User(name="b", role="employee", store_id=s.id); b.set_password("1234")
        dev = Device(client_uid="dev1", store_id=s.id, is_approved=True)
        db.session.add_all([a, b, dev]); db.session.commit()
        now = datetime.now(timezone.utc)
        e1 = Expense(store_id=s.id, created_by=a.id, status="submitted",
                     created_at=now, submitted_at=now, amount=Decimal("100"))
        e2 = Expense(store_id=s.id, created_by=b.id, status="submitted",
                     created_at=now, submitted_at=now, amount=Decimal("200"))
        db.session.add_all([e1, e2]); db.session.commit()
        return a.id, e1.id, e2.id


def _seed_manager_and_employee(app):
    """同店：主管自建一張（is_manager_entry=True）＋員工送一張。"""
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        mgr = User(name="mgr", role="manager", store_id=s.id); mgr.set_password("1234")
        emp = User(name="emp", role="employee", store_id=s.id); emp.set_password("1234")
        dev = Device(client_uid="dev1", store_id=s.id, is_approved=True)
        db.session.add_all([mgr, emp, dev]); db.session.commit()
        now = datetime.now(timezone.utc)
        mgr_e = Expense(store_id=s.id, created_by=mgr.id, status="submitted",
                        created_at=now, submitted_at=now, amount=Decimal("50"),
                        is_manager_entry=True)
        emp_e = Expense(store_id=s.id, created_by=emp.id, status="submitted",
                        created_at=now, submitted_at=now, amount=Decimal("60"))
        db.session.add_all([mgr_e, emp_e]); db.session.commit()
        return emp.id, emp_e.id, mgr_e.id


def _seed_with_handover(app):
    """一張已送出的單，且本店在其後結過一次班。"""
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        emp = User(name="emp", role="employee", store_id=s.id); emp.set_password("1234")
        dev = Device(client_uid="dev1", store_id=s.id, is_approved=True)
        db.session.add_all([emp, dev]); db.session.commit()
        now = datetime.now(timezone.utc)
        e = Expense(store_id=s.id, created_by=emp.id, status="submitted",
                    created_at=now, submitted_at=now, amount=Decimal("70"))
        db.session.add(e); db.session.commit()
        ho = Handover(store_id=s.id, closed_at=now + timedelta(minutes=5),
                      closed_by=emp.id, type="shift")
        db.session.add(ho); db.session.commit()
        return emp.id


def test_review_shows_other_employees_entries(app):
    """複查區改成不分帳號：以員工 A 的身分查，也要看得到員工 B 送的單。"""
    a_id, e1_id, e2_id = _seed_two_employees(app)
    c = _client(app, a_id)
    data = c.get("/expenses/submitted").get_json()
    ids = {e["id"] for e in data["expenses"]}
    assert ids == {e1_id, e2_id}


def test_review_excludes_manager_entries(app):
    """主管自建的單，員工不該在複查區看到——用 id 斷言，不能用序列化裡沒有的
    is_manager_entry 欄位判斷（那個 key 根本不存在，斷言會恆真、測不到東西）。"""
    emp_id, emp_e_id, mgr_e_id = _seed_manager_and_employee(app)
    c = _client(app, emp_id)
    data = c.get("/expenses/submitted").get_json()
    ids = {e["id"] for e in data["expenses"]}
    assert ids == {emp_e_id}
    assert mgr_e_id not in ids


def test_review_still_cleared_by_handover(app):
    """既有行為不回歸：結班後複查區清空（submitted_at 早於最近一次 handover.closed_at）。"""
    emp_id = _seed_with_handover(app)
    c = _client(app, emp_id)
    data = c.get("/expenses/submitted").get_json()
    assert data["expenses"] == []
