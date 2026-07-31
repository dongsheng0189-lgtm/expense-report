import time
from app.extensions import db
from app.models import User, Store, Device


def _login(app, role, idle_ago):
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
