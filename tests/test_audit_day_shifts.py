from datetime import datetime, timezone, date
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense, Handover
from app.audit.service import day_shifts


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        mgr = User(name="mgr", role="manager", store_id=s.id); mgr.set_password("1234")
        db.session.add_all([mgr, Device(client_uid="dev1", store_id=s.id, is_approved=True)])
        db.session.commit()
        return mgr.id, s.id


def _close(sid, mgr_id, when, htype="day"):
    h = Handover(store_id=sid, closed_at=when, closed_by=mgr_id, type=htype)
    db.session.add(h); db.session.flush()
    return h


def _audited(sid, mgr_id, amt, bd, handover_id=None):
    return Expense(store_id=sid, created_by=mgr_id, status="audited",
                   created_at=datetime.now(timezone.utc), amount=Decimal(str(amt)),
                   amount_parse_ok=True, business_date=bd, handover_id=handover_id,
                   audited_by=mgr_id, audited_at=datetime.now(timezone.utc),
                   submitted_at=datetime.now(timezone.utc))


def test_all_morning_batch_counts_as_previous_day(app):
    """整批單 business_date 都是 7/30（>08:00），但被 7/30 早上結班收掉、
    上一次結班在 7/29 → 全算 7/29（邊界看結班不看 8 點）。使用者回報情境。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        _close(sid, mgr_id, datetime(2026, 7, 29, 1, 0, tzinfo=timezone.utc))       # 7/29 09:00 TW
        c2 = _close(sid, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))  # 7/30 10:00 TW
        db.session.add_all([_audited(sid, mgr_id, 100, date(2026, 7, 30), c2.id),
                            _audited(sid, mgr_id, 50, date(2026, 7, 30), c2.id)])
        db.session.commit()
        v29 = day_shifts(sid, "2026-07-29")
        v30 = day_shifts(sid, "2026-07-30")
    assert v29["total"] == 150.0 and v29["count"] == 2
    assert [s["handover_id"] for s in v29["shifts"]] == [c2.id]
    assert v30["shifts"] == [] and v30["total"] == 0    # 那批不在今天


def test_multi_shift_seq_and_totals(app):
    """一營業日內 2 交班 + 1 結班：seq=1,2,3、各小計與 total 正確。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        # 先前有一次結班 7/28 開啟本營業日；本日 3 個 handover
        _close(sid, mgr_id, datetime(2026, 7, 28, 2, 0, tzinfo=timezone.utc))            # 7/28 10:00 TW
        s1 = _close(sid, mgr_id, datetime(2026, 7, 29, 4, 0, tzinfo=timezone.utc), "shift")
        s2 = _close(sid, mgr_id, datetime(2026, 7, 29, 8, 0, tzinfo=timezone.utc), "shift")
        d1 = _close(sid, mgr_id, datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc), "day")
        db.session.add_all([_audited(sid, mgr_id, 100, date(2026, 7, 29), s1.id),
                            _audited(sid, mgr_id, 200, date(2026, 7, 29), s2.id),
                            _audited(sid, mgr_id, 30, date(2026, 7, 29), d1.id)])
        db.session.commit()
        v = day_shifts(sid, "2026-07-28")    # 本營業日 label＝前次結班 7/28
    seqs = [(s["seq"], s["type"], s["subtotal"]) for s in v["shifts"]]
    assert seqs == [(1, "shift", 100.0), (2, "shift", 200.0), (3, "day", 30.0)]
    assert v["total"] == 330.0 and v["count"] == 3


def test_current_interval_includes_open_block(app):
    """最後結班之後、含 open block（已打勾未結）掛在 current(今天)。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        c = _close(sid, mgr_id, datetime(2026, 7, 29, 1, 0, tzinfo=timezone.utc))
        db.session.add(_audited(sid, mgr_id, 70, date(2026, 7, 29), None))  # 未歸班、已打勾
        db.session.commit()
        label = _tw_after(c)  # 見下：current label = c 台灣日期
        v = day_shifts(sid, label)
    open_shifts = [s for s in v["shifts"] if s["handover_id"] is None]
    assert len(open_shifts) == 1 and open_shifts[0]["subtotal"] == 70.0
    assert open_shifts[0]["type"] == "open" and open_shifts[0]["seq"] is None


def _tw_after(handover):
    from app.audit.service import _tw_date
    return _tw_date(handover.closed_at).isoformat()
