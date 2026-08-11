import re
import json
import hashlib

import numpy as np

from app.extensions import db
from app.models.user import User
from app.models.device import Device


def _cfg(data):
    m = re.search(rb'id="app-config"[^>]*>(.*?)</script>', data, re.S)
    return json.loads(m.group(1))


def test_index_renders(app):
    with app.app_context():
        db.create_all()
    r = app.test_client().get("/")
    assert r.status_code == 200
    assert b"app-config" in r.data


def test_index_seed_mode_true_when_empty(app):
    with app.app_context():
        db.create_all()
    r = app.test_client().get("/")
    assert _cfg(r.data)["seedMode"] is True


def test_index_secret_hash_matches_config(app):
    with app.app_context():
        db.create_all()
    r = app.test_client().get("/")
    assert _cfg(r.data)["secretHash"] == hashlib.sha256(b"078*2").hexdigest()


def _make_non_seed():
    sa = User(name="業主", role="super_admin")
    sa.set_password("pw")
    sa.face_encoding = np.zeros(128, dtype=np.float64).tobytes()
    db.session.add(sa)
    db.session.add(Device(client_uid="devOK", is_approved=True))
    db.session.commit()
    return sa.id


def test_index_exempt_even_when_device_unapproved(app):
    with app.app_context():
        db.create_all()
        _make_non_seed()
    c = app.test_client()
    c.set_cookie("device_uid", "bad")
    assert c.get("/").status_code == 200  # '/' 豁免 device gate


def test_secret_hash_null_for_unapproved_device(app):
    with app.app_context():
        db.create_all()
        _make_non_seed()
    c = app.test_client()
    c.set_cookie("device_uid", "bad")
    assert _cfg(c.get("/").data)["secretHash"] is None


def test_secret_hash_present_for_approved_device(app):
    with app.app_context():
        db.create_all()
        _make_non_seed()
    c = app.test_client()
    c.set_cookie("device_uid", "devOK")
    assert _cfg(c.get("/").data)["secretHash"] == hashlib.sha256(b"078*2").hexdigest()


def test_index_injects_identity_when_logged_in(app):
    with app.app_context():
        db.create_all()
        u = User(name="王小明", role="employee")
        u.set_password("p")
        db.session.add(u)
        db.session.commit()
        uid = u.id
    c = app.test_client()
    with c.session_transaction() as s:
        s["user_id"] = uid
    cfg = _cfg(c.get("/").data)
    assert cfg["identity"]["name"] == "王小明"
    assert cfg["identity"]["role"] == "employee"


def test_index_no_identity_when_anonymous(app):
    with app.app_context():
        db.create_all()
    assert _cfg(app.test_client().get("/").data)["identity"] is None


def test_index_injects_identity_with_id(app):
    from app.extensions import db
    from app.models.user import User
    from app.models.store import Store
    from app.models.device import Device
    with app.app_context():
        db.create_all()
        s = Store(name="A店", code="A"); db.session.add(s); db.session.commit()
        sa = User(name="業主", role="super_admin"); sa.set_password("pw")
        dev = Device(client_uid="devSA", store_id=s.id, is_approved=True)
        db.session.add_all([sa, dev]); db.session.commit()
        sa_id = sa.id
    c = app.test_client()
    c.set_cookie("device_uid", "devSA")
    with c.session_transaction() as sess:
        sess["user_id"] = sa_id
        import time; sess["_last_request_at"] = int(time.time())
    html = c.get("/").get_data(as_text=True)
    import json, re
    m = re.search(r'<script id="app-config"[^>]*>(.*?)</script>', html, re.S)
    cfg = json.loads(m.group(1))
    assert cfg["identity"]["id"] == sa_id
    assert cfg["identity"]["role"] == "super_admin"


def test_sw_served_at_root(app):
    with app.app_context():
        db.create_all()
    r = app.test_client().get("/sw.js")
    assert r.status_code == 200
    assert "javascript" in r.headers["Content-Type"]


def test_index_uses_bundle_when_present(app):
    with app.app_context():
        db.create_all()
    app.config["JS_BUNDLE"] = "js/calc.js"
    html = app.test_client().get("/").get_data(as_text=True)
    assert "/static/js/calc.js" in html
    assert "js/main.js" not in html
    assert "js/bootstrap.js" not in html


def test_index_falls_back_to_modules_without_bundle(app):
    with app.app_context():
        db.create_all()
    app.config["JS_BUNDLE"] = None
    html = app.test_client().get("/").get_data(as_text=True)
    assert "/static/js/bootstrap.js" in html
    assert "/static/js/main.js" in html
    assert "js/calc.js" not in html
