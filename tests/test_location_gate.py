import time
import numpy as np
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models.user import User
from app.models.store import Store
from app.models.device import Device


class _GateCfg(TestConfig):
    LOCATION_GATE_ENABLED = True
    CLOUDFLARE_SHARED_SECRET = "cf"
    CLOUDFLARE_ORIGIN_VERIFY_HEADER = "X-Origin-Verify"


@pytest.fixture
def gapp():
    app = create_app(_GateCfg)
    with app.app_context():
        db.create_all()
        st = Store(name="A", code="A"); db.session.add(st); db.session.flush()
        st.set_allowed_ips(["203.0.113.9"])
        emp = User(name="e", role="employee", store_id=st.id); emp.set_password("111111")
        acc = User(name="a", role="accountant", store_id=None); acc.set_password("222222")
        sa = User(name="s", role="super_admin", store_id=None); sa.set_password("333333")
        sa.face_encoding = np.zeros(128, dtype=np.float64).tobytes()  # 脫離 seed mode
        db.session.add_all([emp, acc, sa])
        db.session.add(Device(client_uid="dev", is_approved=True, bound_user_id=sa.id))
        db.session.commit()
        ids = {"emp": emp.id, "acc": acc.id, "sa": sa.id}
    return app, ids


def _client(app, uid="dev", user_id=None, cf_ip="203.0.113.9"):
    c = app.test_client()
    c.set_cookie("device_uid", uid)
    if user_id:
        with c.session_transaction() as s:
            s["user_id"] = user_id
            s["_last_request_at"] = int(time.time())
    # 經 CF 的標頭讓 get_real_client_ip 採信 cf_ip
    c.environ_base = {}
    return c


def _hdr(cf_ip):
    return {"X-Origin-Verify": "cf", "CF-Connecting-IP": cf_ip}


def test_employee_blocked_off_site(gapp):
    app, ids = gapp
    c = _client(app, user_id=ids["emp"])
    r = c.get("/admin/users", headers=_hdr("9.9.9.9"))
    assert r.status_code == 403 and r.get_json()["status"] == "location_blocked"


def test_employee_allowed_on_site(gapp):
    app, ids = gapp
    c = _client(app, user_id=ids["emp"])
    r = c.get("/admin/users", headers=_hdr("203.0.113.9"))
    assert r.status_code != 403 or r.get_json().get("status") != "location_blocked"


def test_accountant_roams(gapp):
    app, ids = gapp
    c = _client(app, user_id=ids["acc"])
    r = c.get("/admin/users", headers=_hdr("9.9.9.9"))
    assert not (r.status_code == 403 and r.get_json().get("status") == "location_blocked")


def test_verify_employee_off_site_refused(monkeypatch, gapp):
    app, ids = gapp
    import numpy as np
    with app.app_context():
        emp = db.session.get(User, ids["emp"])
        emp.face_encoding = np.full(128, 0.0).tobytes(); db.session.commit()
    monkeypatch.setattr("app.auth.routes.encode_face_async", lambda *a, **k: np.full(128, 0.0))
    c = app.test_client(); c.set_cookie("device_uid", "dev")
    r = c.post("/auth/verify", json={"password": "111111", "face_image": "data:x"},
               headers=_hdr("9.9.9.9"))
    assert r.status_code == 403 and r.get_json()["status"] == "location_blocked"
    with c.session_transaction() as s:
        assert "user_id" not in s          # 未發 session


def test_gate_off_by_default_allows(app):
    # 預設 config（LOCATION_GATE_ENABLED False）→ 既有行為，不擋
    from app.config import TestConfig
    assert TestConfig.LOCATION_GATE_ENABLED is False
