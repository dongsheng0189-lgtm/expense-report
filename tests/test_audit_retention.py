from datetime import datetime, timezone, timedelta
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Expense, AuditLog, AppSetting
from app.audit.retention import retention_cutoff, maybe_purge_audit_logs

_TW = timezone(timedelta(hours=8))


def test_retention_cutoff_mid_month():
    # 台灣 2026-08-03 → cutoff = 台灣 2026-07-01 00:00 → UTC 2026-06-30 16:00
    now = datetime(2026, 8, 3, 12, 0, tzinfo=_TW).astimezone(timezone.utc)
    assert retention_cutoff(now) == datetime(2026, 7, 1, tzinfo=_TW).astimezone(timezone.utc)


def test_retention_cutoff_january_wraps_year():
    now = datetime(2026, 1, 15, 12, 0, tzinfo=_TW).astimezone(timezone.utc)
    assert retention_cutoff(now) == datetime(2025, 12, 1, tzinfo=_TW).astimezone(timezone.utc)


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        emp = User(name="emp", role="employee", store_id=s.id); emp.set_password("1234")
        db.session.add(emp); db.session.commit()
        e = Expense(store_id=s.id, created_by=emp.id, status="draft",
                    created_at=datetime.now(timezone.utc), amount=Decimal("100"))
        db.session.add(e); db.session.commit()
        return {"store": s.id, "emp": emp.id, "eid": e.id}


def _add_log(eid, uid, ts):
    lg = AuditLog(expense_id=eid, actor_user_id=uid, action="edit",
                  before_json={}, after_json={}, ts=ts)
    db.session.add(lg); db.session.commit()
    return lg.id


def test_purge_deletes_old_keeps_new(app):
    ids = _seed(app)
    now = datetime(2026, 8, 3, 12, 0, tzinfo=_TW).astimezone(timezone.utc)
    cutoff = retention_cutoff(now)
    with app.app_context():
        old = _add_log(ids["eid"], ids["emp"], cutoff - timedelta(seconds=1))  # 前一刻 → 刪
        edge = _add_log(ids["eid"], ids["emp"], cutoff)                        # cutoff 當刻 → 留
        new = _add_log(ids["eid"], ids["emp"], now)                            # <2 月 → 留
        deleted = maybe_purge_audit_logs(now)
        db.session.commit()
        assert deleted == 1
        remaining = {r.id for r in AuditLog.query.all()}
        assert old not in remaining
        assert edge in remaining and new in remaining


def test_purge_throttled_within_24h(app):
    ids = _seed(app)
    now = datetime(2026, 8, 3, 12, 0, tzinfo=_TW).astimezone(timezone.utc)
    cutoff = retention_cutoff(now)
    with app.app_context():
        _add_log(ids["eid"], ids["emp"], cutoff - timedelta(days=5))  # 舊，第一次會被刪
        assert maybe_purge_audit_logs(now) == 1
        db.session.commit()
        # 再造一筆舊 log，23h 後第二次呼叫應被節流跳過（不重跑）
        old2 = _add_log(ids["eid"], ids["emp"], cutoff - timedelta(days=5))
        assert maybe_purge_audit_logs(now + timedelta(hours=23)) is None
        db.session.commit()
        assert old2 in {r.id for r in AuditLog.query.all()}
        # 超過 24h 後才會再跑
        assert maybe_purge_audit_logs(now + timedelta(hours=25)) == 1
        db.session.commit()


def test_purge_last_purge_setting_written(app):
    ids = _seed(app)
    now = datetime(2026, 8, 3, 12, 0, tzinfo=_TW).astimezone(timezone.utc)
    with app.app_context():
        maybe_purge_audit_logs(now)
        db.session.commit()
        row = db.session.get(AppSetting, "audit_log_last_purge")
        assert row is not None and row.value
