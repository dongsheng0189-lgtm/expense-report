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


def test_recheck_after_reject_rejoins_a_later_handover(app):
    """已歸班的單被會計退回、主管重新打勾後，必須能被「之後的結班」重新收編到新班。

    2026-08-06 實機發現：check() 不清 handover_id，單永遠掛著舊那次結班，而 handover()
    只掃 handover_id IS NULL → 這種單再也不會被任何一次結班收編，主管總表永遠顯示在舊班那格
    （且沒有任何畫面提示它掉隊）。語意上「主管重新簽核＝重新歸班」，故 check 要清歸班。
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
        assert e.handover_id is None, "重新打勾後應回到未歸班，才能被下一次結班收編"

    r2 = c.post("/audit/handover", json={"type": "day"}).get_json()
    assert r2["count"] == 1, "這次結班應收編那張重新打勾的單"
    with app.app_context():
        h2 = r2["handover_id"]
        assert db.session.get(Expense, a1).handover_id == h2   # 移到新班
        assert db.session.get(Expense, a2).handover_id == h1    # 沒被碰的單留在舊班

    # 使用者真正的驗收點：它要出現在「按下結班當下那一班」的格子＝結班台灣日期 −1 天
    # （今天 8/6 按結班 → 算在 8/5 那格），而不是留在被退回前那次結班的格子裡。
    label = (datetime.now(_TW).date() - timedelta(days=1)).isoformat()
    body = c.get(f"/audit/by-date?date={label}").get_json()
    ids = [it["id"] for s in body["shifts"] for it in s["items"]]
    assert a1 in ids, f"重新打勾的單應出現在 {label} 那格（本次結班的班別）"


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
