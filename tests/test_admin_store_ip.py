import time
from app.extensions import db
from app.models.user import User
from app.models.store import Store
from app.models.device import Device


def _login_as(app, uid_val, dev="devSA"):
    c = app.test_client(); c.set_cookie("device_uid", dev)
    with c.session_transaction() as s:
        s["user_id"] = uid_val; s["_last_request_at"] = int(time.time())
    return c


def _seed(app):
    with app.app_context():
        db.create_all()
        st = Store(name="A", code="A"); db.session.add(st); db.session.commit()
        sa = User(name="s", role="super_admin", store_id=None); sa.set_password("111111")
        mgr = User(name="m", role="manager", store_id=st.id); mgr.set_password("222222")
        db.session.add_all([sa, mgr]); db.session.commit()
        db.session.add(Device(client_uid="devSA", is_approved=True, bound_user_id=sa.id))
        db.session.commit()
        return {"sa": sa.id, "mgr": mgr.id, "store": st.id}


def test_set_allowed_ips_ok(app):
    ids = _seed(app)
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/stores/{ids['store']}/allowed-ips", json={"ips": ["1.2.3.4", "10.0.0.0/24"]})
    assert r.status_code == 200
    assert r.get_json()["allowed_ips"] == ["1.2.3.4", "10.0.0.0/24"]
    with app.app_context():
        assert db.session.get(Store, ids["store"]).get_allowed_ips() == ["1.2.3.4", "10.0.0.0/24"]


def test_set_allowed_ips_rejects_bad(app):
    ids = _seed(app)
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/stores/{ids['store']}/allowed-ips", json={"ips": ["not-an-ip"]})
    assert r.status_code == 400


def test_add_current_appends_dedup(app):
    ids = _seed(app)
    c = _login_as(app, ids["sa"])
    hdr = {"X-Origin-Verify": "cf", "CF-Connecting-IP": "203.0.113.50"}
    # 需 CF 信任：測試 config 若無 CF secret，get_real_client_ip 退 remote_addr；
    # 實作者依 edge.py 對齊此測試（核心＝抓當下真實 IP 追加、去重）。
    r = c.post(f"/admin/stores/{ids['store']}/allowed-ips/add-current", headers=hdr)
    assert r.status_code == 200
    first = r.get_json()["allowed_ips"]
    r2 = c.post(f"/admin/stores/{ids['store']}/allowed-ips/add-current", headers=hdr)
    assert r2.get_json()["allowed_ips"] == first     # 去重、不重複追加


def test_allowed_ips_forbidden_for_manager(app):
    ids = _seed(app)
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/stores/{ids['store']}/allowed-ips", json={"ips": ["1.2.3.4"]})
    assert r.status_code == 403


def test_list_stores_includes_allowed_ips(app):
    ids = _seed(app)
    with app.app_context():
        db.session.get(Store, ids["store"]).set_allowed_ips(["1.2.3.4"]); db.session.commit()
    c = _login_as(app, ids["sa"])
    r = c.get("/admin/stores")
    row = [x for x in r.get_json()["stores"] if x["id"] == ids["store"]][0]
    assert row["allowed_ips"] == ["1.2.3.4"]


def test_add_current_forbidden_for_manager(app):
    ids = _seed(app)
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/stores/{ids['store']}/allowed-ips/add-current")
    assert r.status_code == 403


def test_manager_stores_response_hides_allowed_ips(app):
    # 主管完全不該知道白名單功能存在：GET /admin/stores 對 manager 不得夾帶 allowed_ips
    ids = _seed(app)
    with app.app_context():
        db.session.get(Store, ids["store"]).set_allowed_ips(["1.2.3.4"]); db.session.commit()
    mgr = _login_as(app, ids["mgr"])
    for row in mgr.get("/admin/stores").get_json()["stores"]:
        assert "allowed_ips" not in row          # 主管看不到、不知有此功能
    # super_admin 仍看得到（把關者）
    sa = _login_as(app, ids["sa"])
    sa_row = [x for x in sa.get("/admin/stores").get_json()["stores"] if x["id"] == ids["store"]][0]
    assert sa_row["allowed_ips"] == ["1.2.3.4"]
