import time
from datetime import datetime, timezone, date
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); s2 = Store(name="B", code="B")
        db.session.add_all([s, s2]); db.session.commit()
        mgr = User(name="mgr", role="manager", store_id=s.id); mgr.set_password("1234")
        emp = User(name="emp", role="employee", store_id=s.id); emp.set_password("1234")
        dev = Device(client_uid="dev1", store_id=s.id, is_approved=True)
        db.session.add_all([mgr, emp, dev]); db.session.commit()
        now = datetime.now(timezone.utc)
        from decimal import Decimal
        e1 = Expense(store_id=s.id, created_by=emp.id, status="submitted", created_at=now,
                     business_date=date(2026, 7, 7), amount=Decimal("100"), submitted_at=now)
        e2 = Expense(store_id=s.id, created_by=emp.id, status="submitted", created_at=now,
                     business_date=date(2026, 7, 7), amount=Decimal("50"), submitted_at=now)
        other = Expense(store_id=s2.id, created_by=emp.id, status="submitted", created_at=now,
                        business_date=date(2026, 7, 7), amount=Decimal("999"), submitted_at=now)
        db.session.add_all([e1, e2, other]); db.session.commit()
        return mgr.id, s.id


def _client(app, uid):
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    with c.session_transaction() as sess:
        sess["user_id"] = uid; sess["_last_request_at"] = int(time.time())
    return c


def test_pending_groups_by_business_date_with_subtotal(app):
    mgr_id, sid = _seed(app)
    c = _client(app, mgr_id)
    body = c.get("/audit/pending").get_json()
    assert body["status"] == "ok"
    assert len(body["groups"]) == 1
    g = body["groups"][0]
    assert g["business_date"] == "2026-07-07"
    assert g["subtotal"] == 150.0            # 只含本店（100+50），不含他店 999
    assert len(g["items"]) == 2


def test_pending_requires_manager(app):
    _seed(app)
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    assert c.get("/audit/pending").status_code == 401


def test_pending_hides_trail_button_for_log_past_retention(app):
    """歷程按鈕出不出現要跟「按下去拿不拿得到」用同一套保留期判斷：AuditLog 還在 DB、
    但已超過保留期（機會式 purge 尚未跑到，故意不呼叫它模擬這個空窗）時，has_audit_log
    要是 False，前端才不會顯示一顆按下去空空如也的歷程按鈕。"""
    from datetime import timedelta
    from app.models import AuditLog
    from app.audit.retention import retention_cutoff
    mgr_id, sid = _seed(app)
    with app.app_context():
        now = datetime.now(timezone.utc)
        cutoff = retention_cutoff(now)
        e_old = Expense(store_id=sid, created_by=mgr_id, status="submitted", created_at=now,
                        business_date=date(2026, 7, 9), amount=Decimal("10"), submitted_at=now)
        e_new = Expense(store_id=sid, created_by=mgr_id, status="submitted", created_at=now,
                        business_date=date(2026, 7, 9), amount=Decimal("20"), submitted_at=now)
        db.session.add_all([e_old, e_new]); db.session.commit()
        # 超過保留期但故意不跑 maybe_purge_audit_logs，模擬「還在 DB、purge 還沒跑到」的空窗。
        db.session.add(AuditLog(expense_id=e_old.id, actor_user_id=mgr_id, action="edit",
                                before_json={}, after_json={}, ts=cutoff - timedelta(seconds=1)))
        db.session.add(AuditLog(expense_id=e_new.id, actor_user_id=mgr_id, action="edit",
                                before_json={}, after_json={}, ts=now))
        db.session.commit()
        e_old_id, e_new_id = e_old.id, e_new.id
    body = _client(app, mgr_id).get("/audit/pending").get_json()
    items = {it["id"]: it for g in body["groups"] for it in g["items"]}
    assert items[e_old_id]["has_audit_log"] is False, "超過保留期的軌跡不該讓按鈕出現"
    assert items[e_new_id]["has_audit_log"] is True
