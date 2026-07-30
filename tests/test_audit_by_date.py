import time
from datetime import datetime, timezone, date
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense, Handover
from app.audit.service import _tw_date


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        mgr = User(name="mgr", role="manager", store_id=s.id); mgr.set_password("1234")
        db.session.add_all([mgr, Device(client_uid="dev1", store_id=s.id, is_approved=True)])
        db.session.commit()
        return mgr.id, s.id


def _client(app, uid):
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    with c.session_transaction() as sess:
        sess["user_id"] = uid; sess["_last_request_at"] = int(time.time())
    return c


def _close(sid, mgr_id, when, htype="day"):
    h = Handover(store_id=sid, closed_at=when, closed_by=mgr_id, type=htype)
    db.session.add(h); db.session.flush()
    return h


def _audited(sid, mgr_id, amt, bd, handover_id=None, day_seq=None):
    return Expense(store_id=sid, created_by=mgr_id, status="audited",
                   created_at=datetime.now(timezone.utc), amount=Decimal(str(amt)),
                   amount_parse_ok=True, business_date=bd, day_seq=day_seq,
                   handover_id=handover_id, audited_by=mgr_id,
                   audited_at=datetime.now(timezone.utc),
                   submitted_at=datetime.now(timezone.utc))


def test_cross_night_batch_all_under_previous_day(app):
    """跨夜整批（深夜 business_date=7/29 + 早上 8 點後 business_date=7/30）被 7/30 早上
    結班收掉、上一次結班在 7/29 → 選 7/29 看得到整批；選 7/30 看不到。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        _close(sid, mgr_id, datetime(2026, 7, 29, 1, 0, tzinfo=timezone.utc))       # 7/29 09:00 TW
        c2 = _close(sid, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))  # 7/30 10:00 TW
        c2_id = c2.id
        db.session.add_all([
            _audited(sid, mgr_id, 100, date(2026, 7, 29), c2.id),   # 深夜單
            _audited(sid, mgr_id, 40, date(2026, 7, 30), c2.id),    # 早上 8 點後單
        ])
        db.session.commit()
    c = _client(app, mgr_id)
    b29 = c.get("/audit/by-date?date=2026-07-29").get_json()
    assert b29["total"] == 140.0 and b29["count"] == 2
    assert [s["handover_id"] for s in b29["shifts"]] == [c2_id]
    assert "light" in b29["shifts"][0]["items"][0]     # 帶主管端燈號
    b30 = c.get("/audit/by-date?date=2026-07-30").get_json()
    assert b30["shifts"] == [] and b30["total"] == 0.0


def test_submitted_not_in_summary(app):
    """未打勾 submitted 不進總表。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        c2 = _close(sid, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))
        e_ok = _audited(sid, mgr_id, 100, date(2026, 7, 29), c2.id)
        e_sub = Expense(store_id=sid, created_by=mgr_id, status="submitted",
                        created_at=datetime.now(timezone.utc), amount=Decimal("999"),
                        amount_parse_ok=True, business_date=date(2026, 7, 29),
                        submitted_at=datetime.now(timezone.utc))
        db.session.add_all([e_ok, e_sub]); db.session.commit()
    b = _client(app, mgr_id).get("/audit/by-date?date=2026-07-29").get_json()
    assert b["total"] == 100.0 and b["count"] == 1


def test_multi_shift_groups_seq(app):
    mgr_id, sid = _seed(app)
    with app.app_context():
        _close(sid, mgr_id, datetime(2026, 7, 28, 2, 0, tzinfo=timezone.utc))              # 開啟營業日 7/28
        s1 = _close(sid, mgr_id, datetime(2026, 7, 29, 4, 0, tzinfo=timezone.utc), "shift")
        d1 = _close(sid, mgr_id, datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc), "day")
        db.session.add_all([_audited(sid, mgr_id, 100, date(2026, 7, 29), s1.id),
                            _audited(sid, mgr_id, 30, date(2026, 7, 29), d1.id)])
        db.session.commit()
    b = _client(app, mgr_id).get("/audit/by-date?date=2026-07-28").get_json()
    shifts = b["shifts"]
    assert [(s["seq"], s["type"], s["subtotal"]) for s in shifts] == [(1, "shift", 100.0), (2, "day", 30.0)]
    assert b["total"] == 130.0


def test_doc_no_unchanged(app):
    """單號仍以各自 business_date 產出（MMDD-NN），不因歸到別的日期而變。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        _close(sid, mgr_id, datetime(2026, 7, 29, 1, 0, tzinfo=timezone.utc))       # 7/29 09:00 TW
        c2 = _close(sid, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))  # 7/30 10:00 TW
        db.session.add(_audited(sid, mgr_id, 100, date(2026, 7, 30), c2.id, day_seq=1))
        db.session.commit()
    b = _client(app, mgr_id).get("/audit/by-date?date=2026-07-29").get_json()
    assert b["shifts"][0]["items"][0]["doc_no"] == "0730-01"   # 用 7/30，不受歸日影響


def test_by_date_bad_date_400(app):
    mgr_id, sid = _seed(app)
    r = _client(app, mgr_id).get("/audit/by-date?date=notadate")
    assert r.status_code == 400


def test_by_date_scoped_to_store(app):
    mgr_id, sid = _seed(app)
    with app.app_context():
        other = Store(name="B", code="B"); db.session.add(other); db.session.commit()
        c_other = _close(other.id, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))
        c_self = _close(sid, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))
        db.session.add_all([_audited(other.id, mgr_id, 777, date(2026, 7, 29), c_other.id),
                            _audited(sid, mgr_id, 100, date(2026, 7, 29), c_self.id)])
        db.session.commit()
    b = _client(app, mgr_id).get("/audit/by-date?date=2026-07-29").get_json()
    assert b["total"] == 100.0 and b["count"] == 1


def test_summary_dates_lists_interval_labels_desc(app):
    mgr_id, sid = _seed(app)
    with app.app_context():
        _close(sid, mgr_id, datetime(2026, 7, 28, 2, 0, tzinfo=timezone.utc))       # 7/28 10:00 TW
        c2 = _close(sid, mgr_id, datetime(2026, 7, 29, 2, 0, tzinfo=timezone.utc))  # 7/29 10:00 TW
        db.session.add(_audited(sid, mgr_id, 100, date(2026, 7, 28), c2.id))
        db.session.commit()
    b = _client(app, mgr_id).get("/audit/summary-dates").get_json()
    assert b["status"] == "ok"
    # 由 c2 關的區間 label=7/28；current 區間 label=7/29
    assert "2026-07-28" in b["dates"] and "2026-07-29" in b["dates"]
    assert b["dates"] == sorted(b["dates"], reverse=True)
    assert b["dates"].count("2026-07-28") == 1     # 去重
