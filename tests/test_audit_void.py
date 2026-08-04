import time
from datetime import datetime, timezone, date
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense, AuditLog


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        mgr = User(name="mgr", role="manager", store_id=s.id); mgr.set_password("1234")
        emp = User(name="emp", role="employee", store_id=s.id); emp.set_password("1234")
        dev = Device(client_uid="dev1", store_id=s.id, is_approved=True)
        db.session.add_all([mgr, emp, dev]); db.session.commit()
        now = datetime.now(timezone.utc)
        sub = Expense(store_id=s.id, created_by=emp.id, status="submitted", created_at=now,
                      business_date=date(2026, 7, 7), amount=Decimal("100"), submitted_at=now)
        aud = Expense(store_id=s.id, created_by=emp.id, status="audited", created_at=now,
                      business_date=date(2026, 7, 7), amount=Decimal("80"))
        db.session.add_all([sub, aud]); db.session.commit()
        return mgr.id, emp.id, sub.id, aud.id


def _client(app, uid, uid_cookie="dev1"):
    c = app.test_client(); c.set_cookie("device_uid", uid_cookie)
    with c.session_transaction() as sess:
        sess["user_id"] = uid; sess["_last_request_at"] = int(time.time())
    return c


def test_void_submitted_sets_voided_and_logs(app):
    mgr_id, _emp, sub_id, _aud = _seed(app)
    c = _client(app, mgr_id)
    r = c.post(f"/audit/{sub_id}/void")
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    with app.app_context():
        e = db.session.get(Expense, sub_id)
        assert e.status == "voided"                                   # 軟刪、保留可查
        log = AuditLog.query.filter_by(expense_id=sub_id, action="void").one()
        assert log.before_json["status"] == "submitted"
        assert log.after_json["status"] == "voided"


def test_void_only_pending_audited_409(app):
    # 已打勾(audited)不可作廢——只限待稽核(submitted/rejected)
    mgr_id, _emp, _sub, aud_id = _seed(app)
    c = _client(app, mgr_id)
    assert c.post(f"/audit/{aud_id}/void").status_code == 409
    with app.app_context():
        assert db.session.get(Expense, aud_id).status == "audited"


def test_void_excluded_from_pending_list(app):
    mgr_id, _emp, sub_id, _aud = _seed(app)
    c = _client(app, mgr_id)
    c.post(f"/audit/{sub_id}/void")
    r = c.get("/audit/pending")
    ids = {it["id"] for it in r.get_json().get("items", [])}
    assert sub_id not in ids                                          # 作廢後從待稽核消失


def test_employee_cannot_void(app):
    mgr_id, emp_id, sub_id, _aud = _seed(app)
    c = _client(app, emp_id)
    assert c.post(f"/audit/{sub_id}/void").status_code == 403
