import time
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models.user import User
from app.models.store import Store
from app.models.device import Device


class _Cfg(TestConfig):
    REAUTH_LOCK_SECONDS = 300
    REAUTH_LOCK_ENABLED = True   # 功能預設關；此測試組明確開啟以驗證「開啟時」行為


class _CfgReauthOff(TestConfig):
    REAUTH_LOCK_SECONDS = 300    # 不設 REAUTH_LOCK_ENABLED → 繼承預設「關」


@pytest.fixture
def app():
    app = create_app(_Cfg)
    with app.app_context():
        db.create_all()
        st = Store(name="A", code="A"); db.session.add(st); db.session.commit()
        # 脫離 seed mode：一位已建臉的 super_admin + 已核准裝置
        import numpy as np
        sa = User(name="s", role="super_admin", store_id=None); sa.set_password("111111")
        sa.face_encoding = np.zeros(128).tobytes()
        emp = User(name="e", role="employee", store_id=st.id); emp.set_password("222222")
        db.session.add_all([sa, emp])
        db.session.add(Device(client_uid="dev", is_approved=True))
        db.session.commit()
        ids = {"sa": sa.id, "emp": emp.id}
    app._ids = ids
    return app


def _client(app, user_id, last_offset):
    c = app.test_client(); c.set_cookie("device_uid", "dev")
    with c.session_transaction() as s:
        s["user_id"] = user_id
        s["_last_request_at"] = int(time.time()) - last_offset
    return c


def test_short_idle_locks_reauth_required(app):
    # 閒置 6 分（>300s，<1800s）→ reauth_required、session 未清
    c = _client(app, app._ids["sa"], last_offset=360)
    r = c.get("/admin/users")
    assert r.status_code == 401 and r.get_json()["status"] == "reauth_required"
    with c.session_transaction() as s:
        assert s.get("user_id") == app._ids["sa"]      # session 未清


def test_active_within_threshold_ok(app):
    c = _client(app, app._ids["sa"], last_offset=10)   # 剛用過
    r = c.get("/admin/users")
    assert not (r.status_code == 401 and r.get_json().get("status") == "reauth_required")


def test_long_idle_full_logout(app):
    # 閒置 >900s（15 分）→ 完全登出。用 1000s（<1800）以釘住「已改為 15 分」而非舊的 30 分。
    c = _client(app, app._ids["sa"], last_offset=1000)
    r = c.get("/admin/users")
    assert r.status_code == 401 and r.get_json()["status"] == "session_expired"


def test_reauth_disabled_by_default_no_lock():
    # 重驗鎖預設關閉：閒置 6 分（>300 門檻）也不要求重輸 PIN、不清 session（滑動續期）。
    app = create_app(_CfgReauthOff)
    with app.app_context():
        db.create_all()
        st = Store(name="A", code="A"); db.session.add(st); db.session.commit()
        import numpy as np
        sa = User(name="s", role="super_admin"); sa.set_password("111111")
        sa.face_encoding = np.zeros(128).tobytes()
        db.session.add(sa)
        db.session.add(Device(client_uid="dev", is_approved=True))
        db.session.commit()
        said = sa.id
    c = app.test_client(); c.set_cookie("device_uid", "dev")
    with c.session_transaction() as s:
        s["user_id"] = said
        s["_last_request_at"] = int(time.time()) - 360
    r = c.get("/admin/users")
    assert not (r.status_code == 401 and r.get_json().get("status") == "reauth_required")
    with c.session_transaction() as s:
        assert s.get("user_id") == said


def test_reverify_ok_unlocks(app):
    c = _client(app, app._ids["sa"], last_offset=360)   # 鎖定中
    assert c.get("/admin/users").get_json()["status"] == "reauth_required"
    r = c.post("/auth/reverify", json={"password": "111111"})
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    # 解鎖後續請求不再 reauth_required
    assert c.get("/admin/users").get_json().get("status") != "reauth_required"


def test_reverify_wrong_pin(app):
    c = _client(app, app._ids["sa"], last_offset=360)
    r = c.post("/auth/reverify", json={"password": "000000"})
    assert r.get_json()["status"] == "wrong_password"
    # 仍鎖定
    assert c.get("/admin/users").get_json()["status"] == "reauth_required"


def test_reverify_no_session(app):
    c = app.test_client(); c.set_cookie("device_uid", "dev")
    r = c.post("/auth/reverify", json={"password": "111111"})
    assert r.status_code == 401 and r.get_json()["status"] == "not_logged_in"


def test_reverify_wrong_pin_locks_after_threshold(app):
    # reverify 連錯達門檻 → 觸發 P2-b① 鎖定 → 回 429
    c = _client(app, app._ids["sa"], last_offset=360)
    for _ in range(5):
        c.post("/auth/reverify", json={"password": "000000"})
    r = c.post("/auth/reverify", json={"password": "000000"})
    assert r.status_code == 429 and r.get_json()["status"] == "too_many_attempts"


def test_reverify_rejects_other_users_pin(app):
    # 登入身分為 sa（PIN 111111）；用 emp 的 PIN 222222 解鎖應失敗、不得換人
    c = _client(app, app._ids["sa"], last_offset=360)
    r = c.post("/auth/reverify", json={"password": "222222"})  # 別人的 PIN
    assert r.get_json()["status"] == "wrong_password"
    # 仍鎖定、session 仍是 sa
    assert c.get("/admin/users").get_json()["status"] == "reauth_required"
    with c.session_transaction() as s:
        assert s.get("user_id") == app._ids["sa"]
