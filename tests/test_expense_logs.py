import time
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense, AuditLog


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        emp = User(name="emp", role="employee", store_id=s.id); emp.set_password("1234")
        other_emp = User(name="emp2", role="employee", store_id=s.id); other_emp.set_password("1234")
        mgr = User(name="mgr", role="manager", store_id=s.id); mgr.set_password("1234")
        sup = User(name="sup", role="super_admin", store_id=s.id); sup.set_password("1234")
        db.session.add_all([emp, other_emp, mgr, sup]); db.session.commit()
        dev = Device(client_uid="dev1", store_id=s.id, is_approved=True)
        db.session.add(dev); db.session.commit()
        now = datetime.now(timezone.utc)
        e = Expense(store_id=s.id, created_by=emp.id, status="draft",
                    created_at=now, amount=Decimal("100"))
        db.session.add(e); db.session.commit()
        db.session.add_all([
            AuditLog(expense_id=e.id, actor_user_id=emp.id, action="edit",
                     before_json={"amount": 100.0, "category_id": None},
                     after_json={"amount": 120.0, "category_id": None}, ts=now),
            AuditLog(expense_id=e.id, actor_user_id=mgr.id, action="check",
                     before_json=None, after_json={"status": "audited"}, ts=now),
        ])
        db.session.commit()
        return {"store": s.id, "emp": emp.id, "other": other_emp.id,
                "mgr": mgr.id, "sup": sup.id, "eid": e.id}


def _client(app, uid, uid_cookie="dev1"):
    c = app.test_client(); c.set_cookie("device_uid", uid_cookie)
    with c.session_transaction() as sess:
        sess["user_id"] = uid; sess["_last_request_at"] = int(time.time())
    return c


def test_owner_sees_logs(app):
    ids = _seed(app)
    c = _client(app, ids["emp"])
    r = c.get(f"/expenses/{ids['eid']}/logs")
    assert r.status_code == 200
    logs = r.get_json()["logs"]
    # 新→舊。seed 兩筆 ts 相同，靠 id 遞減決勝，所以後寫入的 check 在前。
    assert [l["action"] for l in logs] == ["check", "edit"]
    assert logs[0]["actor_name"] == "mgr" and logs[1]["actor_name"] == "emp"


def test_same_store_manager_sees_logs(app):
    ids = _seed(app)
    assert _client(app, ids["mgr"]).get(f"/expenses/{ids['eid']}/logs").status_code == 200


def test_super_admin_sees_logs(app):
    ids = _seed(app)
    assert _client(app, ids["sup"]).get(f"/expenses/{ids['eid']}/logs").status_code == 200


def test_other_employee_forbidden(app):
    ids = _seed(app)
    assert _client(app, ids["other"]).get(f"/expenses/{ids['eid']}/logs").status_code == 403


def test_cross_store_manager_forbidden(app):
    ids = _seed(app)
    with app.app_context():
        s2 = Store(name="B", code="B"); db.session.add(s2); db.session.commit()
        m2 = User(name="m2", role="manager", store_id=s2.id); m2.set_password("1234")
        db.session.add(m2); db.session.commit()
        d2 = Device(client_uid="dev2", store_id=s2.id, is_approved=True)
        db.session.add(d2); db.session.commit()
        m2_id = m2.id
    c = _client(app, m2_id, uid_cookie="dev2")
    assert c.get(f"/expenses/{ids['eid']}/logs").status_code == 403


def test_missing_404(app):
    ids = _seed(app)
    assert _client(app, ids["emp"]).get("/expenses/999999/logs").status_code == 404


def test_trail_excludes_logs_older_than_retention(app):
    from app.audit.retention import retention_cutoff
    ids = _seed(app)
    with app.app_context():
        cutoff = retention_cutoff(datetime.now(timezone.utc))
        # 造一筆超過 2 個日曆月的舊軌跡（cutoff 前一刻）→ 不應被查到
        db.session.add(AuditLog(expense_id=ids["eid"], actor_user_id=ids["emp"],
                                action="edit", before_json={}, after_json={},
                                ts=cutoff - timedelta(seconds=1)))
        db.session.commit()
    r = _client(app, ids["emp"]).get(f"/expenses/{ids['eid']}/logs")
    assert r.status_code == 200
    # seed 的兩筆（now）仍在，舊那筆被濾掉 → 仍是 2 筆（新→舊）
    assert [l["action"] for l in r.get_json()["logs"]] == ["check", "edit"]


def _seed_with_reject(app):
    """另建一組 seed：ts 明確遞增、且有一筆會計退回，供排序與姓名遮蔽兩測使用。
    上面的 _seed 兩筆 ts 相同（靠 id 決勝），驗不出真正的時間排序。"""
    ids = _seed(app)
    with app.app_context():
        acc = User(name="acc", role="accountant", store_id=ids["store"]); acc.set_password("1234")
        db.session.add(acc); db.session.commit()
        now = datetime.now(timezone.utc)
        # 用相對於現在的時間，不寫死日期，免得隨台灣日曆漂移撞到保留邊界。
        e_log = AuditLog.query.filter_by(expense_id=ids["eid"], action="edit").one()
        c_log = AuditLog.query.filter_by(expense_id=ids["eid"], action="check").one()
        e_log.ts = now - timedelta(minutes=30)
        c_log.ts = now - timedelta(minutes=20)
        db.session.add(AuditLog(expense_id=ids["eid"], actor_user_id=acc.id, action="reject",
                                before_json=None, after_json={"status": "rejected"},
                                ts=now - timedelta(minutes=10)))
        db.session.commit()
    return ids


def test_logs_newest_first(app):
    ids = _seed_with_reject(app)
    c = _client(app, ids["mgr"])
    logs = c.get(f"/expenses/{ids['eid']}/logs").get_json()["logs"]
    ts_list = [r["ts"] for r in logs]
    assert ts_list == sorted(ts_list, reverse=True), "單據歷程要新→舊"


def test_reject_log_hides_actor_name(app):
    """會計退回不顯示會計姓名——姓名在後端就不給，不是前端隱藏。"""
    ids = _seed_with_reject(app)
    c = _client(app, ids["mgr"])
    rows = {r["action"]: r for r in c.get(f"/expenses/{ids['eid']}/logs").get_json()["logs"]}
    assert rows["reject"]["actor_name"] is None
    assert rows["check"]["actor_name"] is not None   # 其他動作照常有名字


def _seed_with_all_accountant_actions(app):
    """再建一組 seed：涵蓋會計的三個動作（reject／reconcile／move_period）＋主管的 check/edit，
    驗證匿名範圍擴大到「會計的所有動作」（§1b 使用者裁決）。
    用相對於現在的時間，理由同 _seed_with_reject：不寫死日期，免得隨台灣日曆漂移撞到保留邊界。"""
    ids = _seed(app)
    with app.app_context():
        acc = User(name="acc", role="accountant", store_id=ids["store"]); acc.set_password("1234")
        db.session.add(acc); db.session.commit()
        now = datetime.now(timezone.utc)
        db.session.add_all([
            AuditLog(expense_id=ids["eid"], actor_user_id=acc.id, action="reject",
                     before_json={"status": "audited"}, after_json={"status": "rejected"},
                     ts=now - timedelta(minutes=15)),
            AuditLog(expense_id=ids["eid"], actor_user_id=acc.id, action="reconcile",
                     before_json=None, after_json={"status": "reconciled"},
                     ts=now - timedelta(minutes=10)),
            AuditLog(expense_id=ids["eid"], actor_user_id=acc.id, action="move_period",
                     before_json={"period_id": 1}, after_json={"period_id": 2},
                     ts=now - timedelta(minutes=5)),
        ])
        db.session.commit()
    return ids


def test_accountant_actions_all_hide_actor_name(app):
    """會計的動作全部匿名：reject／reconcile／move_period 都不給姓名，主管的 check／edit 照舊顯示姓名。
    理由（§1b）：只匿名 reject 不夠——主管看到 reconcile 那一列帶著會計姓名，還是能反推出退回者是誰。"""
    ids = _seed_with_all_accountant_actions(app)
    c = _client(app, ids["mgr"])
    rows = {r["action"]: r for r in c.get(f"/expenses/{ids['eid']}/logs").get_json()["logs"]}
    assert rows["reject"]["actor_name"] is None
    assert rows["reconcile"]["actor_name"] is None
    assert rows["move_period"]["actor_name"] is None
    assert rows["check"]["actor_name"] is not None
    assert rows["edit"]["actor_name"] is not None
