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


# ---------- §1c 改用 AuditLog.actor_role 做匿名判斷 ----------

def _seed_accountant_edit(app):
    """把 _seed 的單子推到「會計可改金額」的狀態，讓測試能走真端點 PATCH /reconcile/<id>。
    audited_at 留 NULL＝沒走過主管打勾，會計才改得動金額（見 app/reconcile/routes.py edit()）。"""
    ids = _seed(app)
    with app.app_context():
        acc = User(name="acc", role="accountant", store_id=ids["store"]); acc.set_password("1234")
        db.session.add(acc); db.session.commit()
        e = db.session.get(Expense, ids["eid"])
        e.status = "audited"
        e.submitted_at = datetime.now(timezone.utc)
        e.amount_parse_ok = True
        db.session.commit()
        ids["acc"] = acc.id
    return ids


def test_accountant_amount_edit_hides_actor_name(app):
    """核心（§1c）：會計改金額走的是 action="edit"，不在舊的動作清單裡，
    主管以前會看到「王會計・修改：金額 100→450」——資訊量最大的一列。
    改用 actor_role 判斷後，這一列不給姓名。"""
    ids = _seed_accountant_edit(app)
    r = _client(app, ids["acc"]).patch(f"/reconcile/{ids['eid']}", json={"amount": 450})
    assert r.status_code == 200, r.get_json()
    logs = _client(app, ids["mgr"]).get(f"/expenses/{ids['eid']}/logs").get_json()["logs"]
    # 新→舊，會計那筆 edit 最新
    acc_edit = logs[0]
    assert acc_edit["action"] == "edit"
    assert [(c["field"], c["to"]) for c in acc_edit["changes"]] == [("金額", 450.0)]
    assert acc_edit["actor_name"] is None, "會計改金額不能顯示是哪個會計"
    # 沒修過頭：員工自己在 seed 留下的那筆 edit（金額 100→120）仍然顯示姓名
    emp_edit = next(l for l in logs[1:] if l["action"] == "edit")
    assert emp_edit["actor_name"] == "emp"
    assert [(c["field"], c["to"]) for c in emp_edit["changes"]] == [("金額", 120.0)]


def test_accountant_edit_writes_actor_role(app):
    """新寫入的 log 真的有記到當下角色（走真端點驗，不是只驗 model 欄位存在）。"""
    ids = _seed_accountant_edit(app)
    assert _client(app, ids["acc"]).patch(
        f"/reconcile/{ids['eid']}", json={"amount": 450}).status_code == 200
    with app.app_context():
        lg = (AuditLog.query.filter_by(expense_id=ids["eid"], action="edit")
              .order_by(AuditLog.id.desc()).first())
        assert lg.actor_role == "accountant"


def test_manager_and_employee_roles_still_show_name(app):
    """別修過頭：主管的 edit／check／void 與員工的 edit 都還顯示姓名。"""
    ids = _seed(app)
    with app.app_context():
        now = datetime.now(timezone.utc)
        db.session.add_all([
            AuditLog(expense_id=ids["eid"], actor_user_id=ids["mgr"], action="edit",
                     actor_role="manager",
                     before_json={"amount": 120.0, "category_id": None},
                     after_json={"amount": 130.0, "category_id": None},
                     ts=now - timedelta(minutes=9)),
            AuditLog(expense_id=ids["eid"], actor_user_id=ids["mgr"], action="check",
                     actor_role="manager", before_json=None,
                     after_json={"status": "audited"}, ts=now - timedelta(minutes=6)),
            AuditLog(expense_id=ids["eid"], actor_user_id=ids["mgr"], action="void",
                     actor_role="manager", before_json={"status": "submitted"},
                     after_json={"status": "voided"}, ts=now - timedelta(minutes=3)),
        ])
        # 員工自己改（角色 employee）
        db.session.add(AuditLog(expense_id=ids["eid"], actor_user_id=ids["emp"],
                                action="edit", actor_role="employee",
                                before_json={"amount": 100.0, "category_id": None},
                                after_json={"amount": 110.0, "category_id": None},
                                ts=now - timedelta(minutes=1)))
        db.session.commit()
    logs = _client(app, ids["mgr"]).get(f"/expenses/{ids['eid']}/logs").get_json()["logs"]
    named = [l for l in logs if l["actor_name"] is not None]
    assert {l["action"] for l in named} == {"edit", "check", "void"}
    assert all(l["actor_name"] is not None for l in logs), "沒有任何一列該被匿名"
    assert {l["actor_name"] for l in logs} == {"emp", "mgr"}


def test_legacy_null_actor_role_keeps_1b_behaviour(app):
    """向後相容：既有 log（actor_role IS NULL）完全維持 §1b 的行為——
    reject／reconcile／move_period 仍匿名（不會有任何一列從匿名變回顯示姓名），
    而 action="edit" 仍顯示姓名（edit 同時是主管/員工的動作，不能一律蓋掉）。"""
    ids = _seed_with_all_accountant_actions(app)   # 這組 seed 全是 actor_role 未給值的舊式 log
    with app.app_context():
        # 補一筆「舊資料的 edit」：即使 actor 現在是會計，舊 log 沒角色資訊 → 維持顯示姓名
        acc_id = User.query.filter_by(role="accountant").first().id
        db.session.add(AuditLog(expense_id=ids["eid"], actor_user_id=acc_id, action="edit",
                                before_json={"amount": 100.0, "category_id": None},
                                after_json={"amount": 999.0, "category_id": None},
                                ts=datetime.now(timezone.utc) - timedelta(minutes=1)))
        db.session.commit()
        assert AuditLog.query.filter(AuditLog.actor_role.isnot(None)).count() == 0
    logs = _client(app, ids["mgr"]).get(f"/expenses/{ids['eid']}/logs").get_json()["logs"]
    rows = {}
    for l in logs:
        rows.setdefault(l["action"], []).append(l)
    assert rows["reject"][0]["actor_name"] is None
    assert rows["reconcile"][0]["actor_name"] is None
    assert rows["move_period"][0]["actor_name"] is None
    assert rows["check"][0]["actor_name"] is not None
    assert all(l["actor_name"] is not None for l in rows["edit"]), "舊 edit 維持顯示姓名"


def test_admin_logs_hides_accountant_name_for_manager_and_super_admin(app):
    """§1d 使用者裁決推翻 §1c 原範圍限定：操作記錄 (/audit/logs) 也套用與單據歷程相同的
    匿名判斷，不分呼叫者角色——連 super_admin 也看不到會計姓名（原本這條測試鎖的是
    「操作記錄仍顯示會計姓名」，§1d 反轉了這個方向：這裡改成鎖新行為，不是弱化斷言）。
    日期用「現在的台灣日期」算，不寫死。"""
    ids = _seed_accountant_edit(app)
    assert _client(app, ids["acc"]).patch(
        f"/reconcile/{ids['eid']}", json={"amount": 450}).status_code == 200
    today_tw = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8))).date()
    for uid_key in ("mgr", "sup"):
        r = _client(app, ids[uid_key]).get(f"/audit/logs?date={today_tw.isoformat()}&store_id={ids['store']}")
        assert r.status_code == 200
        items = r.get_json()["items"]
        assert "acc" not in {i["actor_name"] for i in items}, (
            f"{uid_key} 不能在操作記錄看到會計姓名")
        # 沒修過頭：主管自己的動作（check，seed 裡 mgr 做的）仍要顯示姓名
        assert "mgr" in {i["actor_name"] for i in items}
