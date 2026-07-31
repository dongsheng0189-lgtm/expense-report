import time

import numpy as np
import pytest

from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Store, User, Device


class _Cfg(TestConfig):
    REQUIRE_FACE_ON_CREATE = True   # 專測「必錄臉」開啟時的行為


@pytest.fixture
def app():
    app = create_app(_Cfg)
    with app.app_context():
        db.create_all()
        st = Store(name="A", code="A"); db.session.add(st); db.session.commit()
        sa = User(name="經理", role="super_admin"); sa.set_password("111111")
        sa.face_encoding = np.zeros(128).tobytes()
        db.session.add(sa)
        db.session.add(Device(client_uid="devSA", is_approved=True))
        db.session.commit()
        app._sa = sa.id; app._store = st.id
    return app


def _c(app):
    c = app.test_client(); c.set_cookie("device_uid", "devSA")
    with c.session_transaction() as s:
        s["user_id"] = app._sa; s["_last_request_at"] = int(time.time())
    return c


def _payload(app, **kw):
    p = {"name": "新員工", "password": "222222", "role": "employee", "store_id": app._store}
    p.update(kw)
    return p


def test_create_without_face_is_rejected(app):
    r = _c(app).post("/admin/users", json=_payload(app))
    assert r.status_code == 400 and r.get_json()["status"] == "face_required"
    with app.app_context():
        assert User.query.filter_by(name="新員工").first() is None


def test_create_with_undetected_face_is_rejected(app, monkeypatch):
    monkeypatch.setattr("app.admin.routes.encode_face_async", lambda *_a, **_k: None)
    r = _c(app).post("/admin/users", json=_payload(app, face_image="data:x"))
    assert r.status_code == 400 and r.get_json()["status"] == "face_not_found"
    with app.app_context():
        assert User.query.filter_by(name="新員工").first() is None


def test_create_with_valid_face_creates_user_with_encoding(app, monkeypatch):
    monkeypatch.setattr("app.admin.routes.encode_face_async", lambda *_a, **_k: np.zeros(128))
    r = _c(app).post("/admin/users", json=_payload(app, face_image="data:x"))
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    with app.app_context():
        u = User.query.filter_by(name="新員工").first()
        assert u is not None and u.face_encoding is not None


def test_approve_device_new_user_requires_face(app):
    with app.app_context():
        pend = Device(client_uid="devPend", store_id=None, is_approved=False)
        db.session.add(pend); db.session.commit()
        pend_id = pend.id
    r = _c(app).post(f"/admin/devices/{pend_id}/approve",
                     json={"new_user": {"name": "無臉員工", "password": "222222", "role": "employee", "store_id": app._store}})
    assert r.status_code == 400 and r.get_json()["status"] == "face_required"
    with app.app_context():
        assert User.query.filter_by(name="無臉員工").first() is None


def test_create_accountant_without_face_ok(app):
    r = _c(app).post("/admin/users", json={"name": "會計X", "password": "123456", "role": "accountant"})
    assert r.status_code == 200 and r.get_json()["status"] == "ok"


def test_create_employee_without_face_still_blocked(app):
    r = _c(app).post("/admin/users", json={"name": "員工X", "password": "123456",
                                           "role": "employee", "store_id": app._store})
    assert r.status_code == 400 and r.get_json()["status"] == "face_required"


def test_approve_device_new_user_with_face_stores_encoding(app, monkeypatch):
    monkeypatch.setattr("app.admin.routes.encode_face_async", lambda *_a, **_k: np.zeros(128))
    with app.app_context():
        pend = Device(client_uid="devPend2", store_id=None, is_approved=False)
        db.session.add(pend); db.session.commit()
        pend_id = pend.id
    r = _c(app).post(f"/admin/devices/{pend_id}/approve",
                     json={"new_user": {"name": "有臉員工", "password": "222222", "role": "employee",
                                        "store_id": app._store, "face_image": "data:x"}})
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    with app.app_context():
        u = User.query.filter_by(name="有臉員工").first()
        assert u is not None and u.face_encoding is not None
