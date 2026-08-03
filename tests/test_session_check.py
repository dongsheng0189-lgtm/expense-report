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


def test_session_ok_when_logged_in_not_idle(app):
    # 客端黑幕點擊時打 /auth/session：session 還在 → 200 ok（黑幕清掉續用）
    c = _login(app, "manager", 60)          # 閒置 1 分 < 15 分
    r = c.get("/auth/session")
    assert r.status_code == 200
    assert r.get_json()["status"] == "ok"


def test_session_401_when_idle_expired(app):
    # 閒置逾時：先經 _idle_gate 清 session → 401（黑幕導回計算機）
    c = _login(app, "manager", 16 * 60)     # 16 分 > 15 分
    r = c.get("/auth/session")
    assert r.status_code == 401


def test_session_401_when_not_logged_in(app):
    with app.app_context():
        db.create_all()
    c = app.test_client()
    r = c.get("/auth/session")
    assert r.status_code == 401
    assert r.get_json()["status"] == "not_logged_in"
