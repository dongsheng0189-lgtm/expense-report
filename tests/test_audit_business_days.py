from datetime import datetime, timezone, date
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense, Handover
from app.audit.service import list_business_days, _tw_date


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


def test_tw_date_converts_naive_utc_to_taiwan():
    # 2026-07-30 01:00 UTC → 台灣 09:00 → 7/30
    assert _tw_date(datetime(2026, 7, 30, 1, 0)) == date(2026, 7, 30)
    # 2026-07-29 20:00 UTC → 台灣隔日 04:00 → 7/30
    assert _tw_date(datetime(2026, 7, 29, 20, 0)) == date(2026, 7, 30)
    assert _tw_date(None) is None


def test_interval_label_is_close_date_minus_one(app):
    """區間 label＝該次結班台灣日期的前一天（＝按下結班當下歸前一天）。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        # 兩次結班：7/29 09:00 TW(=01:00 UTC)、7/30 10:00 TW(=02:00 UTC)
        c1 = _close(sid, mgr_id, datetime(2026, 7, 29, 1, 0, tzinfo=timezone.utc))
        c2 = _close(sid, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))
        # c2 收的那批：business_date 全是 7/30（早上 8 點後）
        db.session.add_all([_audited(sid, mgr_id, 100, date(2026, 7, 30), c2.id)])
        db.session.commit()
        days = list_business_days(sid)
    labels = [d["date"] for d in days]
    # 由 c2(7/30) 關閉的區間 label＝結班日 −1＝7/29
    assert any(d["date"] == "2026-07-29" and d["before_id"] == c2.id for d in days)
    # 由 c1(7/29) 關閉的區間 label＝結班日 −1＝7/28
    assert any(d["date"] == "2026-07-28" and d["before_id"] == c1.id for d in days)
    # current 區間（c2 之後）label＝最後結班 c2 台灣日期＝7/30，before_id=None
    assert any(d["date"] == "2026-07-30" and d["before_id"] is None for d in days)
    # 新到舊
    assert labels == sorted(labels, reverse=True)


def test_first_ever_close_labels_close_date_minus_one(app):
    """使用者實際情境：昨天按『返回上一次』刪掉 7/29 的結班後，今天(7/31)再結班＝
    史上第一次結班，收進的舊單最早 business_date 是 7/29。label 要用『結班當下台灣
    日 −1』＝7/30，不可用最早單子的 business_date(7/29)。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        c = _close(sid, mgr_id, datetime(2026, 7, 31, 1, 0, tzinfo=timezone.utc))  # 7/31 09:00 TW
        cid = c.id
        db.session.add_all([_audited(sid, mgr_id, 100, date(2026, 7, 29), c.id),
                            _audited(sid, mgr_id, 50, date(2026, 7, 30), c.id)])
        db.session.commit()
        days = list_business_days(sid)
    closed = [d for d in days if d["before_id"] == cid]
    assert len(closed) == 1 and closed[0]["date"] == "2026-07-30"   # 7/31 − 1，不是最早單 7/29


def test_skipped_day_close_labels_by_close_date_not_previous_close(app):
    """跳過一天沒結班：7/29 結、7/30 沒結、7/31 才結。7/31 收的批 label＝7/31−1＝7/30，
    不是『上一次結班日 7/29』。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        _close(sid, mgr_id, datetime(2026, 7, 29, 1, 0, tzinfo=timezone.utc))       # 7/29 09:00 TW
        c3 = _close(sid, mgr_id, datetime(2026, 7, 31, 1, 0, tzinfo=timezone.utc))   # 7/31 09:00 TW（跳過 7/30）
        c3id = c3.id
        db.session.add(_audited(sid, mgr_id, 100, date(2026, 7, 30), c3.id))
        db.session.commit()
        days = list_business_days(sid)
    closed = [d for d in days if d["before_id"] == c3id]
    assert len(closed) == 1 and closed[0]["date"] == "2026-07-30"   # 7/31 − 1，不是 7/29


def test_no_day_close_gives_single_current_interval(app):
    mgr_id, sid = _seed(app)
    with app.app_context():
        db.session.add(_audited(sid, mgr_id, 50, date(2026, 7, 7)))  # 未歸班、無結班
        db.session.commit()
        days = list_business_days(sid)
    # 史上無結班 → 只有 current 區間、label=今天
    assert len(days) == 1 and days[0]["before_id"] is None
