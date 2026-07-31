from datetime import datetime, timezone, timedelta
from app.extensions import db
from app.models.user import User
from app.models.store import Store
from app.models.device import Device
from app.models.login_lock import LoginLock
from app.models.security_event import SecurityEvent


def _login_as(app, user_id, uid="devSA"):
    c = app.test_client()
    c.set_cookie("device_uid", uid)
    with c.session_transaction() as s:
        s["user_id"] = user_id
        import time
        s["_last_request_at"] = int(time.time())
    return c


def _base(app):
    with app.app_context():
        db.create_all()
        store = Store(name="A店", code="A")
        db.session.add(store); db.session.commit()
        sa = User(name="老闆", role="super_admin", store_id=None)
        sa.set_password("111111")
        mgr = User(name="店長", role="manager", store_id=store.id)
        mgr.set_password("222222")
        db.session.add_all([sa, mgr]); db.session.commit()
        dev = Device(client_uid="devSA", is_approved=True, bound_user_id=sa.id)
        db.session.add(dev); db.session.commit()
        return {"sa": sa.id, "mgr": mgr.id, "store": store.id}


def _now():
    return datetime.now(timezone.utc)


def test_overview_lists_active_locks_events_and_unack(app):
    ids = _base(app)
    with app.app_context():
        # 2026-07-31：永久鎖語意——locked_until 只是「鎖定於此時」的標記，不再是到期時間，
        # 所以無論標記時間是未來或過去，只要非 None 就代表仍鎖定中（解鎖只能靠經理刪除該列）。
        db.session.add(LoginLock(key="dev1|1.1.1.1", lock_count=1,
                                 locked_until=_now() + timedelta(minutes=20)))
        db.session.add(LoginLock(key="dev2|2.2.2.2", lock_count=1,
                                 locked_until=_now() - timedelta(minutes=5)))
        db.session.add(SecurityEvent(event_type="login_lockout", detail="e1"))
        db.session.commit()
    c = _login_as(app, ids["sa"])
    r = c.get("/admin/security/overview")
    assert r.status_code == 200
    body = r.get_json()
    assert body["status"] == "ok"
    keys = [l["device_uid"] + "|" + l["ip"] for l in body["active_locks"]]
    assert "dev1|1.1.1.1" in keys and "dev2|2.2.2.2" in keys
    assert body["unack_count"] == 1
    assert len(body["events"]) == 1
    # 資安頁版本號：只走這支已認證的 super_admin API
    assert "version" in body
    assert isinstance(body["version"], str)


def test_overview_forbidden_for_non_super_admin(app):
    ids = _base(app)
    c = _login_as(app, ids["mgr"], uid="devSA")
    r = c.get("/admin/security/overview")
    assert r.status_code == 403


def test_ack_marks_all_unread(app):
    ids = _base(app)
    with app.app_context():
        db.session.add(SecurityEvent(event_type="login_lockout", detail="a"))
        db.session.add(SecurityEvent(event_type="login_lockout", detail="b"))
        db.session.commit()
    c = _login_as(app, ids["sa"])
    r = c.post("/admin/security/ack")
    assert r.status_code == 200
    assert r.get_json()["unack_count"] == 0
    with app.app_context():
        assert SecurityEvent.query.filter(SecurityEvent.acknowledged_at.is_(None)).count() == 0
        one = SecurityEvent.query.first()
        assert one.acknowledged_by == ids["sa"]


def test_unlock_deletes_lock(app):
    ids = _base(app)
    with app.app_context():
        db.session.add(LoginLock(key="devX|9.9.9.9", lock_count=1,
                                 locked_until=_now() + timedelta(minutes=20)))
        db.session.commit()
        lid = LoginLock.query.filter_by(key="devX|9.9.9.9").first().id
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/security/locks/{lid}/unlock")
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    with app.app_context():
        assert db.session.get(LoginLock, lid) is None


def test_unlock_404_when_missing(app):
    ids = _base(app)
    c = _login_as(app, ids["sa"])
    r = c.post("/admin/security/locks/99999/unlock")
    assert r.status_code == 404


def test_block_device_revokes(app):
    ids = _base(app)
    with app.app_context():
        d = Device(client_uid="devLost", is_approved=True)
        db.session.add(d); db.session.commit()
        db.session.add(LoginLock(key="devLost|8.8.8.8", lock_count=1,
                                 locked_until=_now() + timedelta(minutes=20)))
        db.session.commit()
        lid = LoginLock.query.filter_by(key="devLost|8.8.8.8").first().id
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/security/locks/{lid}/block-device")
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    with app.app_context():
        assert Device.query.filter_by(client_uid="devLost").first().is_revoked is True


def test_block_device_400_when_no_device(app):
    ids = _base(app)
    with app.app_context():
        db.session.add(LoginLock(key="-|7.7.7.7", lock_count=1,
                                 locked_until=_now() + timedelta(minutes=20)))
        db.session.commit()
        lid = LoginLock.query.filter_by(key="-|7.7.7.7").first().id
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/security/locks/{lid}/block-device")
    assert r.status_code == 400
    assert "裝置" in r.get_json()["message"]


def test_lock_actions_and_ack_forbidden_for_non_super_admin(app):
    ids = _base(app)
    c = _login_as(app, ids["mgr"], uid="devSA")
    r1 = c.post("/admin/security/ack")
    r2 = c.post("/admin/security/locks/1/unlock")
    r3 = c.post("/admin/security/locks/1/block-device")
    assert r1.status_code == 403
    assert r2.status_code == 403
    assert r3.status_code == 403
