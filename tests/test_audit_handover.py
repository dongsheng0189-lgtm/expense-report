import time
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense, Handover, AccountingPeriod

_TW = timezone(timedelta(hours=8))


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        mgr = User(name="mgr", role="manager", store_id=s.id); mgr.set_password("1234")
        emp = User(name="emp", role="employee", store_id=s.id); emp.set_password("1234")
        dev = Device(client_uid="dev1", store_id=s.id, is_approved=True)
        db.session.add_all([mgr, emp, dev]); db.session.commit()
        now = datetime.now(timezone.utc)

        def mk(status, amt):
            # audited 的單一定同時帶 audited_by/audited_at —— /audit/<id>/check 是唯一
            # 產生 audited 的入口，它一定會蓋這兩個欄位。fixture 不補就不是真實資料，
            # 而 audited_at IS NOT NULL 正是交班掃描用來排除「會計 manual 單」的判別依據。
            return Expense(store_id=s.id, created_by=emp.id, status=status,
                           created_at=now, amount=Decimal(str(amt)),
                           audited_by=(mgr.id if status == "audited" else None),
                           audited_at=(now if status == "audited" else None))
        a1 = mk("audited", 100); a2 = mk("audited", 50); sub = mk("submitted", 999)
        db.session.add_all([a1, a2, sub]); db.session.commit()
        return mgr.id, s.id, a1.id, a2.id, sub.id


def _client(app, uid):
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    with c.session_transaction() as sess:
        sess["user_id"] = uid; sess["_last_request_at"] = int(time.time())
    return c


def test_handover_stamps_audited_open_only(app):
    mgr_id, sid, a1, a2, sub = _seed(app)
    c = _client(app, mgr_id)
    r = c.post("/audit/handover", json={"type": "shift"}).get_json()
    assert r["status"] == "ok" and r["count"] == 2 and r["type"] == "shift"
    with app.app_context():
        h = Handover.query.one()
        assert db.session.get(Expense, a1).handover_id == h.id
        assert db.session.get(Expense, a2).handover_id == h.id
        assert db.session.get(Expense, sub).handover_id is None  # submitted 不歸班


def test_empty_handover_ok(app):
    # 空班（0 筆可歸）也允許交班/結班：門市當班沒單子仍要能結班（記錄「這天有結班、無單」）。
    mgr_id, sid, a1, a2, sub = _seed(app)
    c = _client(app, mgr_id)
    c.post("/audit/handover", json={"type": "shift"})       # 先歸掉 a1/a2
    r = c.post("/audit/handover", json={"type": "day"})      # 第二次已無可歸單
    assert r.status_code == 200
    body = r.get_json()
    assert body["status"] == "ok" and body["count"] == 0 and body["type"] == "day"
    with app.app_context():
        assert Handover.query.count() == 2                  # 兩次交班都有建 Handover
        # 空班不影響既有歸班：a1/a2 仍掛第一次交班、submitted/其它不動
        assert db.session.get(Expense, sub).handover_id is None


def test_recheck_after_reject_stays_in_original_handover(app):
    """已歸班的單被會計退回、主管重新確認後，必須維持掛在原本那次結班。

    使用者裁決（2026-08-06）：班別＝當初交接的歷史事實，那一班主管已經交接核對過，
    事後不該被追加或抽走單據。被退回的單「今日事今日畢」，月結前就會處理完。
    主管要看得出它被重新確認過，靠的是 resubmitted_at 標記（見另一個測試），不是換班。
    """
    mgr_id, sid, a1, a2, sub = _seed(app)
    c = _client(app, mgr_id)
    r1 = c.post("/audit/handover", json={"type": "day"}).get_json()
    assert r1["count"] == 2
    with app.app_context():
        h1 = Handover.query.one().id
        e = db.session.get(Expense, a1)
        assert e.handover_id == h1
        # 模擬會計退回：只改 status/退回原因，不動 handover_id（＝ /reconcile/<id>/reject 的行為）
        e.status = "rejected"; e.reject_reason = "金額不符"
        db.session.commit()

    assert c.post(f"/audit/{a1}/check").status_code == 200
    with app.app_context():
        e = db.session.get(Expense, a1)
        assert e.status == "audited"
        assert e.handover_id == h1, "重新確認不得改變歸班——班別是交接當下的歷史事實"
        assert e.resubmitted_at is not None, "重送時間要留著，總表才顯示得出 🔄 標記"

    # 之後再結班也不該把它收編走（它已經有歸班，不在 handover_id IS NULL 的掃描範圍）
    r2 = c.post("/audit/handover", json={"type": "day"}).get_json()
    assert r2["count"] == 0, "已歸班的單不該被後續結班重新收編"
    with app.app_context():
        assert db.session.get(Expense, a1).handover_id == h1

    # 總表上它仍出現在原本那一班的班別分組裡
    label = (datetime.now(_TW).date() - timedelta(days=1)).isoformat()
    body = c.get(f"/audit/by-date?date={label}").get_json()
    sh1 = next(s for s in body["shifts"] if s["handover_id"] == h1)
    assert a1 in [it["id"] for it in sh1["items"]], "重新確認過的單要留在原班的分組裡"


def test_undo_reopens_last(app):
    mgr_id, sid, a1, a2, sub = _seed(app)
    c = _client(app, mgr_id)
    c.post("/audit/handover", json={"type": "shift"})
    r = c.post("/audit/handover/undo", json={}).get_json()
    assert r["status"] == "ok" and r["reopened"] == 2
    with app.app_context():
        assert Handover.query.count() == 0
        assert db.session.get(Expense, a1).handover_id is None


def _seed_super_admin(app):
    with app.app_context():
        sa = User(name="業主", role="super_admin"); sa.set_password("1234")
        db.session.add(sa); db.session.commit()
        return sa.id


def test_super_admin_handover_with_body_store_id(app):
    mgr_id, sid, a1, a2, sub = _seed(app)
    sa_id = _seed_super_admin(app)
    c = _client(app, sa_id)
    r = c.post("/audit/handover", json={"type": "shift", "store_id": sid})
    assert r.status_code == 200
    body = r.get_json()
    assert body["status"] == "ok" and body["count"] == 2
    with app.app_context():
        h = Handover.query.one()
        assert h.store_id == sid
        assert db.session.get(Expense, a1).handover_id == h.id
        assert db.session.get(Expense, a2).handover_id == h.id
        assert db.session.get(Expense, sub).handover_id is None


def test_super_admin_handover_missing_store_id_400(app):
    mgr_id, sid, a1, a2, sub = _seed(app)
    sa_id = _seed_super_admin(app)
    c = _client(app, sa_id)
    r = c.post("/audit/handover", json={"type": "shift"})
    assert r.status_code == 400


def test_super_admin_handover_invalid_store_id_400(app):
    mgr_id, sid, a1, a2, sub = _seed(app)
    sa_id = _seed_super_admin(app)
    c = _client(app, sa_id)
    r = c.post("/audit/handover", json={"type": "shift", "store_id": "not-a-number"})
    assert r.status_code == 400


# ---------------------------------------------------------------------------
# 結班重蓋 period_id（結班＝會計日邊界）。
# handover() 內用 datetime.now() 取結班時刻，帳務日 = 台灣今天 −1 天，無法注入時鐘，
# 故期別一律以「相對今天」建（避免寫死年份的日期脆弱測試，見既有 grace_period fixture）。
# ---------------------------------------------------------------------------

def _today_tw():
    return datetime.now(timezone.utc).astimezone(_TW).date()


def _mk_period(label, start, end, status="open", lock_past=False):
    lock_at = (datetime.now(timezone.utc) - timedelta(days=1) if lock_past
               else datetime.now(timezone.utc) + timedelta(days=30))
    p = AccountingPeriod(label=label, start_date=start, end_date=end,
                         lock_at=lock_at, status=status)
    db.session.add(p); db.session.flush()
    return p


def _seed_overlay(app, *, prev_status="open", prev_lock_past=False, initial="next"):
    """建兩期：prev 含帳務日(今天−1)、nxt 接在其後。audited 單初始落 initial 指定的期。
    回 dict(mgr, sid, emp, aid, prev, nxt, next_start)。"""
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        mgr = User(name="mgr", role="manager", store_id=s.id); mgr.set_password("1234")
        emp = User(name="emp", role="employee", store_id=s.id); emp.set_password("1234")
        dev = Device(client_uid="dev1", store_id=s.id, is_approved=True)
        db.session.add_all([mgr, emp, dev]); db.session.commit()

        today = _today_tw()
        shift_date = today - timedelta(days=1)          # 本次結班帳務日
        prev_start = shift_date - timedelta(days=20)
        prev_end = today                                # 含 shift_date 與今天
        next_start = prev_end + timedelta(days=1)
        next_end = next_start + timedelta(days=30)
        prev = _mk_period("prev", prev_start, prev_end,
                          status=prev_status, lock_past=prev_lock_past)
        nxt = _mk_period("next", next_start, next_end, status="open")

        now = datetime.now(timezone.utc)
        init_pid = prev.id if initial == "prev" else nxt.id
        a = Expense(store_id=s.id, created_by=emp.id, status="audited",
                    created_at=now, amount=Decimal("100"),
                    audited_by=mgr.id, audited_at=now,
                    business_date=next_start, period_id=init_pid)
        db.session.add(a); db.session.commit()
        return dict(mgr=mgr.id, sid=s.id, emp=emp.id, aid=a.id,
                    prev=prev.id, nxt=nxt.id, next_start=next_start)


def test_handover_overlays_period_to_settlement(app):
    # 已簽核單原落 nxt（凌晨單暫定次期）→ 被帳務日落 prev 的結班掃到 → 重蓋 prev。
    d = _seed_overlay(app)
    c = _client(app, d["mgr"])
    r = c.post("/audit/handover", json={"type": "day"}).get_json()
    assert r["status"] == "ok" and r["count"] == 1
    with app.app_context():
        e = db.session.get(Expense, d["aid"])
        assert e.period_id == d["prev"]
        assert e.handover_id is not None


def test_handover_skips_unaudited_then_scans_after_check(app):
    # 未簽核(submitted)單不被結班掃到、期別不變；主管簽核後下次結班才掃到並重蓋。
    d = _seed_overlay(app)
    with app.app_context():
        sub = Expense(store_id=d["sid"], created_by=d["emp"], status="submitted",
                      created_at=datetime.now(timezone.utc), amount=Decimal("30"),
                      business_date=d["next_start"], period_id=d["nxt"])
        db.session.add(sub); db.session.commit()
        sub_id = sub.id
    c = _client(app, d["mgr"])
    c.post("/audit/handover", json={"type": "day"})
    with app.app_context():
        e = db.session.get(Expense, sub_id)
        assert e.period_id == d["nxt"]          # 未簽核 → 不重蓋
        assert e.handover_id is None
    # 主管簽核後再結班 → 被掃到並重蓋到帳務日所屬期
    c.post(f"/audit/{sub_id}/check")
    c.post("/audit/handover", json={"type": "day"})
    with app.app_context():
        e = db.session.get(Expense, sub_id)
        assert e.period_id == d["prev"]
        assert e.handover_id is not None


def test_handover_rollforward_when_settlement_period_closed(app):
    # 帳務日所屬期已封月 → 掃到的單順延到下一個未封月的期（合併下個月）。
    d = _seed_overlay(app, prev_status="closed", initial="prev")
    c = _client(app, d["mgr"])
    r = c.post("/audit/handover", json={"type": "day"}).get_json()
    assert r["status"] == "ok" and r["count"] == 1
    with app.app_context():
        e = db.session.get(Expense, d["aid"])
        assert e.period_id == d["nxt"]          # roll-forward 落下一未封月期


def test_handover_does_not_overlay_manual_backfill(app):
    # 會計 manual 補登單（audited_at NULL）不被掃、期別保留。
    d = _seed_overlay(app)
    with app.app_context():
        manual = Expense(store_id=d["sid"], created_by=d["emp"], status="reconciled",
                         created_at=datetime.now(timezone.utc), amount=Decimal("40"),
                         business_date=d["next_start"], period_id=d["nxt"],
                         audited_at=None)
        db.session.add(manual); db.session.commit()
        mid = manual.id
    c = _client(app, d["mgr"])
    c.post("/audit/handover", json={"type": "day"})
    with app.app_context():
        m = db.session.get(Expense, mid)
        assert m.period_id == d["nxt"]          # audited_at NULL → 期別不動
        assert m.handover_id is None


def test_empty_shift_still_creates_handover_with_periods(app):
    # 空班（第二次無單可掃）仍成立、Handover 照建、無單可蓋。
    d = _seed_overlay(app)
    c = _client(app, d["mgr"])
    c.post("/audit/handover", json={"type": "shift"})       # 掃掉 audited 那筆
    r = c.post("/audit/handover", json={"type": "day"}).get_json()
    assert r["status"] == "ok" and r["count"] == 0
    with app.app_context():
        assert Handover.query.count() == 2


def test_by_date_item_exposes_resubmitted_at(app):
    """主管總表要拿得到 resubmitted_at，前端才畫得出 🔄 已重新確認 標記。
    會計端 reconcile/serialize.py 早就帶這個欄位了，這裡補主管端缺的那一份。"""
    mgr_id, sid, a1, a2, sub = _seed(app)
    c = _client(app, mgr_id)
    c.post("/audit/handover", json={"type": "day"})
    with app.app_context():
        e = db.session.get(Expense, a1)
        e.status = "rejected"; db.session.commit()
    assert c.post(f"/audit/{a1}/check").status_code == 200

    label = (datetime.now(_TW).date() - timedelta(days=1)).isoformat()
    body = c.get(f"/audit/by-date?date={label}").get_json()
    items = [it for s in body["shifts"] for it in s["items"]]
    got = next(it for it in items if it["id"] == a1)
    assert got["resubmitted_at"], "被退回後重新確認的單要帶出重送時間"
    # 沒被退回過的單這個欄位是 null（不是缺鍵），前端才能安心用 !! 判斷
    untouched = next(it for it in items if it["id"] == a2)
    assert "resubmitted_at" in untouched and untouched["resubmitted_at"] is None
