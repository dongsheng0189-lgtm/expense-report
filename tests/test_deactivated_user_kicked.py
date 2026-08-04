import time
from datetime import datetime, timezone
from app.extensions import db
from app.models import User, Store, Device


def _setup(app, role="manager"):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        u = User(name="u", role=role, store_id=(s.id if role in ("employee", "manager") else None))
        u.set_password("123456")
        db.session.add_all([u, Device(client_uid="dev1", store_id=s.id, is_approved=True)])
        db.session.commit(); uid = u.id
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    with c.session_transaction() as sess:
        sess["user_id"] = uid
        sess["_last_request_at"] = int(time.time())
    return c, uid


def test_active_user_not_kicked(app):
    c, _ = _setup(app, "manager")
    assert c.get("/audit/pending").status_code != 401


def test_deactivated_user_kicked_session_expired(app):
    c, uid = _setup(app, "manager")
    with app.app_context():
        db.session.get(User, uid).active = False
        db.session.commit()
    r = c.get("/audit/pending")
    assert r.status_code == 401
    assert r.get_json().get("status") == "session_expired"


def test_deleted_user_kicked_session_expired(app):
    c, uid = _setup(app, "manager")
    with app.app_context():
        db.session.get(User, uid).deleted_at = datetime.now(timezone.utc)
        db.session.commit()
    r = c.get("/audit/pending")
    assert r.status_code == 401
    assert r.get_json().get("status") == "session_expired"


def test_deactivated_employee_kicked_on_expense_endpoint(app):
    c, uid = _setup(app, "employee")
    with app.app_context():
        db.session.get(User, uid).active = False
        db.session.commit()
    r = c.get("/expenses/submitted")
    assert r.status_code == 401
    assert r.get_json().get("status") == "session_expired"
