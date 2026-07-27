import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models.user import User
from app.models.store import Store
from app.models.device import Device
from app.models.push_subscription import PushSubscription


@pytest.fixture
def app():
    app = create_app(TestConfig)
    app.config["VAPID_PUBLIC_KEY"] = "pub"
    app.config["VAPID_PRIVATE_KEY"] = "priv"
    with app.app_context():
        db.create_all()
        store = Store(name="A店", code="A"); db.session.add(store); db.session.commit()
        sa = User(name="老闆", role="super_admin", store_id=None); sa.set_password("111111")
        mgr = User(name="店長", role="manager", store_id=store.id); mgr.set_password("222222")
        db.session.add_all([sa, mgr]); db.session.commit()
        db.session.add(Device(client_uid="devSA", is_approved=True, bound_user_id=sa.id))
        db.session.add(Device(client_uid="devM", is_approved=True, bound_user_id=mgr.id))
        db.session.commit()
        app._ids = {"sa": sa.id, "mgr": mgr.id}
    yield app


def _login(app, user_id, uid):
    import time
    c = app.test_client()
    c.set_cookie("device_uid", uid)
    with c.session_transaction() as s:
        s["user_id"] = user_id
        s["_last_request_at"] = int(time.time())
    return c


def test_public_key_ok_for_super_admin(app):
    c = _login(app, app._ids["sa"], "devSA")
    r = c.get("/admin/push/public-key")
    assert r.status_code == 200 and r.get_json()["key"] == "pub"


def test_public_key_forbidden_for_manager(app):
    c = _login(app, app._ids["mgr"], "devM")
    assert c.get("/admin/push/public-key").status_code == 403


def test_subscribe_then_upsert(app):
    c = _login(app, app._ids["sa"], "devSA")
    body = {"endpoint": "https://push/x", "keys": {"p256dh": "k1", "auth": "a1"}}
    assert c.post("/admin/push/subscribe", json=body).status_code == 200
    body2 = {"endpoint": "https://push/x", "keys": {"p256dh": "k2", "auth": "a2"}}
    assert c.post("/admin/push/subscribe", json=body2).status_code == 200
    with app.app_context():
        rows = PushSubscription.query.filter_by(endpoint="https://push/x").all()
        assert len(rows) == 1 and rows[0].p256dh == "k2"   # upsert 不新增


def test_subscribe_missing_fields_400(app):
    c = _login(app, app._ids["sa"], "devSA")
    assert c.post("/admin/push/subscribe", json={"endpoint": "x"}).status_code == 400


def test_subscribe_disabled_503(app):
    app.config["VAPID_PUBLIC_KEY"] = ""
    app.config["VAPID_PRIVATE_KEY"] = ""
    c = _login(app, app._ids["sa"], "devSA")
    body = {"endpoint": "https://push/x", "keys": {"p256dh": "k", "auth": "a"}}
    assert c.post("/admin/push/subscribe", json=body).status_code == 503


def test_unsubscribe_deletes_own(app):
    c = _login(app, app._ids["sa"], "devSA")
    body = {"endpoint": "https://push/y", "keys": {"p256dh": "k", "auth": "a"}}
    c.post("/admin/push/subscribe", json=body)
    assert c.post("/admin/push/unsubscribe", json={"endpoint": "https://push/y"}).status_code == 200
    with app.app_context():
        assert PushSubscription.query.filter_by(endpoint="https://push/y").count() == 0


def test_public_key_disabled_response(app):
    app.config["VAPID_PUBLIC_KEY"] = ""
    app.config["VAPID_PRIVATE_KEY"] = ""
    c = _login(app, app._ids["sa"], "devSA")
    r = c.get("/admin/push/public-key")
    assert r.status_code == 200
    body = r.get_json()
    assert body == {"status": "disabled"}
    assert "key" not in body


def test_unsubscribe_cannot_delete_other_users_subscription(app):
    with app.app_context():
        sa2 = User(name="老闆2", role="super_admin", store_id=None)
        sa2.set_password("333333")
        db.session.add(sa2); db.session.commit()
        db.session.add(Device(client_uid="devSA2", is_approved=True, bound_user_id=sa2.id))
        db.session.commit()
        sa2_id = sa2.id

    c_a = _login(app, app._ids["sa"], "devSA")
    c_b = _login(app, sa2_id, "devSA2")

    body = {"endpoint": "https://push/bshared", "keys": {"p256dh": "k", "auth": "a"}}
    assert c_b.post("/admin/push/subscribe", json=body).status_code == 200

    r = c_a.post("/admin/push/unsubscribe", json={"endpoint": "https://push/bshared"})
    assert r.status_code == 200
    with app.app_context():
        assert PushSubscription.query.filter_by(endpoint="https://push/bshared").count() == 1
