from app.extensions import db
from app.models.user import User
from app.models.store import Store
from app.models.device import Device


def _login_as(app, user_id, uid="devMgr"):
    c = app.test_client()
    c.set_cookie("device_uid", uid)
    with c.session_transaction() as s:
        s["user_id"] = user_id
        import time; s["_last_request_at"] = int(time.time())
    return c


def _base(app):
    with app.app_context():
        db.create_all()
        a = Store(name="A店", code="A"); b = Store(name="B店", code="B")
        db.session.add_all([a, b]); db.session.commit()
        sa = User(name="業主", role="super_admin"); sa.set_password("pw")
        mgr = User(name="店長A", role="manager", store_id=a.id); mgr.set_password("pw")
        # 管理者自己的已核准裝置（供登入用）
        mgr_dev = Device(client_uid="devMgr", store_id=a.id, is_approved=True)
        sa_dev = Device(client_uid="devSA", is_approved=True)
        # 待核准裝置
        pend_a = Device(client_uid="pendA", store_id=a.id, device_name="A新機")
        pend_b = Device(client_uid="pendB", store_id=b.id, device_name="B新機")
        db.session.add_all([sa, mgr, mgr_dev, sa_dev, pend_a, pend_b]); db.session.commit()
        return {"a": a.id, "b": b.id, "sa": sa.id, "mgr": mgr.id,
                "pend_a": pend_a.id, "pend_b": pend_b.id}


def test_list_devices_purges_stale_pending(app):
    # 載入裝置列表時，順手清掉超過 10 分鐘仍未核准的待核准裝置（不出現在列表、且從 DB 刪除）
    from datetime import datetime, timezone, timedelta
    ids = _base(app)
    with app.app_context():
        stale = Device(client_uid="staleP", store_id=ids["a"], is_approved=False)
        stale.created_at = datetime.now(timezone.utc) - timedelta(minutes=11)
        db.session.add(stale)
        db.session.commit()
    c = _login_as(app, ids["sa"], uid="devSA")
    r = c.get("/admin/devices")
    uids = {d["client_uid"] for d in r.get_json()["devices"]}
    assert "staleP" not in uids
    assert "pendA" in uids  # 新近的待核准仍在
    with app.app_context():
        assert Device.query.filter_by(client_uid="staleP").first() is None


def test_manager_lists_own_store_approved_plus_all_pending(app):
    # 主管：本店已認證裝置 + 所有未認證（待核准）裝置（不受店別限制）；別店已認證不可見。
    ids = _base(app)
    with app.app_context():
        b_approved = Device(client_uid="bApprovedDev", store_id=ids["b"], is_approved=True)
        db.session.add(b_approved); db.session.commit()
    c = _login_as(app, ids["mgr"])
    r = c.get("/admin/devices")
    uids = {d["client_uid"] for d in r.get_json()["devices"]}
    assert "pendA" in uids and "devMgr" in uids
    assert "pendB" in uids            # 待核准不受店別限制：別店的待核准也看得到
    assert "bApprovedDev" not in uids  # 已認證裝置仍受店別限制
    assert "devSA" not in uids         # 別人的已認證裝置不可見


def test_super_admin_store_filter_only_narrows_approved(app):
    ids = _base(app)
    with app.app_context():
        a_approved = Device(client_uid="aApprovedDev", store_id=ids["a"], is_approved=True)
        db.session.add(a_approved); db.session.commit()
    c = _login_as(app, ids["sa"], uid="devSA")
    all_r = c.get("/admin/devices")
    assert {d["client_uid"] for d in all_r.get_json()["devices"]} >= {"pendA", "pendB"}
    filtered = c.get(f"/admin/devices?store_id={ids['b']}")
    uids = {d["client_uid"] for d in filtered.get_json()["devices"]}
    assert "aApprovedDev" not in uids           # 已認證受選店過濾
    assert "pendA" in uids and "pendB" in uids  # 待核准恆顯示、不受選店過濾


def test_manager_cannot_approve_other_store_device(app):
    ids = _base(app)
    with app.app_context():
        other_dev = Device(client_uid="bApproved", store_id=ids["b"], is_approved=True)
        db.session.add(other_dev); db.session.commit()
        other_dev_id = other_dev.id
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/devices/{other_dev_id}/approve", json={})
    assert r.status_code == 403
    r2 = c.post(f"/admin/devices/{other_dev_id}/revoke", json={})
    assert r2.status_code == 403


def test_manager_claims_unassigned_pending_device(app):
    ids = _base(app)
    with app.app_context():
        pend = Device(client_uid="unassignedNew", store_id=None, device_name="新機")
        db.session.add(pend); db.session.commit()
        pend_id = pend.id
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/devices/{pend_id}/approve",
               json={"new_user": {"name": "小華", "password": "123456", "role": "employee"}})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        d = db.session.get(Device, pend_id)
        assert d.is_approved is True
        assert d.store_id == ids["a"]
        emp = db.session.get(User, d.bound_user_id)
        assert emp.name == "小華"
        assert emp.store_id == ids["a"]


def test_super_admin_approve_bare_rejected(app):
    # 裸核准（不換新機也不換帳號，僅給 store_id）已移除：無 new_user/bound_user_id 一律 400。
    ids = _base(app)
    with app.app_context():
        pend = Device(client_uid="saPendingBare", store_id=None)
        db.session.add(pend); db.session.commit()
        pend_id = pend.id
    c = _login_as(app, ids["sa"], uid="devSA")
    r = c.post(f"/admin/devices/{pend_id}/approve", json={})
    assert r.status_code == 400
    assert r.get_json()["message"] == "nothing to approve"
    with app.app_context():
        assert db.session.get(Device, pend_id).is_approved is False

    r2 = c.post(f"/admin/devices/{pend_id}/approve", json={"store_id": ids["a"]})
    assert r2.status_code == 400
    assert r2.get_json()["message"] == "nothing to approve"
    with app.app_context():
        d = db.session.get(Device, pend_id)
        assert d.is_approved is False
        assert d.store_id is None


def test_approve_with_new_account_binds_user(app):
    ids = _base(app)
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/devices/{ids['pend_a']}/approve",
               json={"new_user": {"name": "小明", "password": "123456", "role": "employee"}})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        d = db.session.get(Device, ids["pend_a"])
        assert d.is_approved is True and d.bound_user_id is not None
        assert db.session.get(User, d.bound_user_id).name == "小明"


def test_approve_rebind_existing_revokes_old(app):
    ids = _base(app)
    with app.app_context():
        emp = User(name="小明", role="employee", store_id=ids["a"]); emp.set_password("1234")
        db.session.add(emp); db.session.commit()
        old = Device(client_uid="oldPhone", store_id=ids["a"],
                     is_approved=True, bound_user_id=emp.id)
        db.session.add(old); db.session.commit()
        emp_id, old_id = emp.id, old.id
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/devices/{ids['pend_a']}/approve",
               json={"bound_user_id": emp_id})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        assert db.session.get(Device, old_id).is_revoked is True   # 舊機撤銷
        assert db.session.get(Device, ids["pend_a"]).is_approved is True


def test_revoke_device(app):
    ids = _base(app)
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/devices/{ids['pend_a']}/revoke", json={})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        assert db.session.get(Device, ids["pend_a"]).is_revoked is True


def test_delete_device_removes_row_any_status(app):
    # 刪除：不論狀態都能把裝置列從 DB 永久刪除（此處測已核准的裝置）
    ids = _base(app)
    with app.app_context():
        appr = Device(client_uid="apprA", store_id=ids["a"], is_approved=True)
        db.session.add(appr); db.session.commit()
        appr_id = appr.id
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/devices/{appr_id}/delete")
    assert r.status_code == 200
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        assert db.session.get(Device, appr_id) is None


def test_delete_revoked_device(app):
    # 已撤銷的裝置也能刪
    ids = _base(app)
    with app.app_context():
        rev = Device(client_uid="revA", store_id=ids["a"], is_approved=True, is_revoked=True)
        db.session.add(rev); db.session.commit()
        rev_id = rev.id
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/devices/{rev_id}/delete")
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        assert db.session.get(Device, rev_id) is None


def test_delete_device_missing_returns_404(app):
    ids = _base(app)
    c = _login_as(app, ids["mgr"])
    r = c.post("/admin/devices/999999/delete")
    assert r.status_code == 404


def test_manager_cannot_delete_other_store_device(app):
    ids = _base(app)
    with app.app_context():
        other = Device(client_uid="bApprovedDel", store_id=ids["b"], is_approved=True)
        db.session.add(other); db.session.commit()
        other_id = other.id
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/devices/{other_id}/delete")
    assert r.status_code == 403
    with app.app_context():
        assert db.session.get(Device, other_id) is not None


def test_employee_cannot_delete_device(app):
    ids = _base(app)
    with app.app_context():
        emp = User(name="員工", role="employee", store_id=ids["a"]); emp.set_password("pw")
        db.session.add(emp); db.session.commit()
        emp_id = emp.id
    c = _login_as(app, emp_id)
    r = c.post(f"/admin/devices/{ids['pend_a']}/delete")
    assert r.status_code == 403
    with app.app_context():
        assert db.session.get(Device, ids["pend_a"]) is not None


def test_manager_cannot_create_superadmin_via_approve(app):
    ids = _base(app)
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/devices/{ids['pend_a']}/approve",
               json={"new_user": {"name": "壞人", "password": "123456", "role": "super_admin"}})
    assert r.status_code == 403
    with app.app_context():
        assert User.query.filter_by(name="壞人").first() is None
        assert db.session.get(Device, ids["pend_a"]).is_approved is False


def test_manager_cannot_rebind_to_other_store_user(app):
    ids = _base(app)
    with app.app_context():
        other_emp = User(name="B店員工", role="employee", store_id=ids["b"])
        other_emp.set_password("1234")
        db.session.add(other_emp); db.session.commit()
        other_dev = Device(client_uid="bPhone", store_id=ids["b"],
                            is_approved=True, bound_user_id=other_emp.id)
        db.session.add(other_dev); db.session.commit()
        other_emp_id, other_dev_id = other_emp.id, other_dev.id
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/devices/{ids['pend_a']}/approve",
               json={"bound_user_id": other_emp_id})
    assert r.status_code == 403
    with app.app_context():
        assert db.session.get(Device, other_dev_id).is_revoked is False
        pend = db.session.get(Device, ids["pend_a"])
        assert pend.is_approved is False
        assert pend.bound_user_id is None


def test_manager_cannot_rebind_to_superadmin(app):
    ids = _base(app)
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/devices/{ids['pend_a']}/approve",
               json={"bound_user_id": ids["sa"]})
    assert r.status_code == 403
    with app.app_context():
        pend = db.session.get(Device, ids["pend_a"])
        assert pend.is_approved is False
        assert pend.bound_user_id is None


def test_approve_new_user_requires_name_password(app):
    ids = _base(app)
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/devices/{ids['pend_a']}/approve",
               json={"new_user": {"name": "小明", "role": "employee"}})
    assert r.status_code == 400
    with app.app_context():
        assert db.session.get(Device, ids["pend_a"]).is_approved is False


def test_super_admin_clear_pending_deletes_all_pending(app):
    # 經理（super_admin）一鍵清除待核准：所有待核准裝置從 DB 刪除；已核准/已撤銷不動。
    ids = _base(app)
    with app.app_context():
        rev = Device(client_uid="revokedDev", store_id=ids["a"],
                     is_approved=False, is_revoked=True)
        db.session.add(rev); db.session.commit()
        rev_id = rev.id
    c = _login_as(app, ids["sa"], uid="devSA")
    r = c.post("/admin/devices/pending/clear")
    assert r.status_code == 200
    assert r.get_json()["cleared"] == 2  # pendA + pendB
    with app.app_context():
        assert Device.query.filter_by(client_uid="pendA").first() is None
        assert Device.query.filter_by(client_uid="pendB").first() is None
        # 已核准與已撤銷的裝置保留
        assert Device.query.filter_by(client_uid="devMgr").first() is not None
        assert Device.query.filter_by(client_uid="devSA").first() is not None
        assert db.session.get(Device, rev_id) is not None


def test_manager_clear_pending_clears_all_pending(app):
    # 主管清除待核准＝清全部未認證裝置（待核准與店別無關，比照經理）；已認證不動。
    ids = _base(app)
    with app.app_context():
        unassigned = Device(client_uid="unassignedPend", store_id=None, is_approved=False)
        db.session.add(unassigned); db.session.commit()
    c = _login_as(app, ids["mgr"])
    r = c.post("/admin/devices/pending/clear")
    assert r.status_code == 200
    assert r.get_json()["cleared"] == 3  # pendA + pendB + unassignedPend
    with app.app_context():
        assert Device.query.filter_by(client_uid="pendA").first() is None
        assert Device.query.filter_by(client_uid="pendB").first() is None
        assert Device.query.filter_by(client_uid="unassignedPend").first() is None
        assert Device.query.filter_by(client_uid="devMgr").first() is not None  # 已認證不動


def test_employee_cannot_clear_pending(app):
    ids = _base(app)
    with app.app_context():
        emp = User(name="員工", role="employee", store_id=ids["a"]); emp.set_password("pw")
        db.session.add(emp); db.session.commit()
        emp_id = emp.id
    c = _login_as(app, emp_id)
    r = c.post("/admin/devices/pending/clear")
    assert r.status_code == 403
    with app.app_context():
        assert Device.query.filter_by(client_uid="pendA").first() is not None


def test_approve_bound_user_id_non_int_returns_400(app):
    ids = _base(app)
    c = _login_as(app, ids["mgr"])
    r = c.post(f"/admin/devices/{ids['pend_a']}/approve",
               json={"bound_user_id": "abc"})
    assert r.status_code == 400
    assert r.get_json()["status"] == "error"
    with app.app_context():
        assert db.session.get(Device, ids["pend_a"]).is_approved is False
