"""C1 回歸：audited 在本 branch 變成過渡狀態（會計會把它推進 reconciled/rejected），
主管端所有彙整查詢卻還在用 status=="audited" 當「主管已打勾」的判斷式，
導致會計一動手，這些彙整就悄悄漏掉那些單。
「主管已打勾／已認列」這件事現在對應的集合是 CHECKED_STATUSES = (audited, reconciled, rejected)。"""
import time
from datetime import datetime, timezone, date, timedelta
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense, Handover, Category, AccountingPeriod


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        mgr = User(name="mgr", role="manager", store_id=s.id); mgr.set_password("1234")
        emp = User(name="emp", role="employee", store_id=s.id); emp.set_password("1234")
        acct = User(name="acct", role="accountant"); acct.set_password("1234")
        dev = Device(client_uid="dev1", store_id=s.id, is_approved=True)
        cat = Category(name="雜項", level=1)
        db.session.add_all([mgr, emp, acct, dev, cat]); db.session.commit()
        return mgr.id, emp.id, acct.id, s.id, cat.id


def _mgr_client(app, uid):
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    with c.session_transaction() as sess:
        sess["user_id"] = uid; sess["_last_request_at"] = int(time.time())
    return c


def _acct_client(app, uid):
    # 會計是跨店角色，不吃 device 綁定；沿用 test_reconcile_* 的既有寫法（不帶 device_uid cookie 也可）
    c = app.test_client()
    with c.session_transaction() as sess:
        sess["user_id"] = uid; sess["_last_request_at"] = int(time.time())
    return c


def _audited(store_id, emp_id, mgr_id, amt, bd, handover_id=None):
    now = datetime.now(timezone.utc)
    return Expense(store_id=store_id, created_by=emp_id, status="audited",
                   created_at=now, submitted_at=now, business_date=bd,
                   amount=Decimal(str(amt)), amount_parse_ok=True,
                   audited_by=mgr_id, audited_at=now, handover_id=handover_id)


def test_closed_day_total_unchanged_after_accountant_reconciles(app):
    """已結班(closed) 的營業日：會計把裡面一筆單核銷後，/audit/by-date 的當日總額不應改變。
    修正前：by-date 的 query 只認 status in (submitted, audited)，reconciled 一出現就從
    總額消失 —— 一個已經結束的營業日，總額卻會因為會計動作事後改變（甚至歸零）。"""
    mgr_id, emp_id, acct_id, sid, cat_id = _seed(app)
    bd = date(2026, 7, 8)
    with app.app_context():
        # 結班在 7/9 早上 09:00 TW → 該營業日 label＝結班日 −1＝7/8（＝bd）
        h = Handover(store_id=sid, closed_at=datetime(2026, 7, 9, 1, tzinfo=timezone.utc),
                     closed_by=mgr_id, type="day")
        db.session.add(h); db.session.flush()
        e = _audited(sid, emp_id, mgr_id, 100, bd, handover_id=h.id)
        db.session.add(e); db.session.commit()
        eid = e.id

    mgr = _mgr_client(app, mgr_id)
    before = mgr.get(f"/audit/by-date?date={bd.isoformat()}").get_json()
    assert before["total"] == 100.0
    assert before["count"] == 1

    acct = _acct_client(app, acct_id)
    assert acct.post(f"/reconcile/{eid}/approve").status_code == 200
    with app.app_context():
        assert db.session.get(Expense, eid).status == "reconciled"

    after = mgr.get(f"/audit/by-date?date={bd.isoformat()}").get_json()
    assert after["total"] == 100.0, "已結班營業日的總額不該因會計核銷而改變/歸零"
    assert after["count"] == 1


def test_handover_items_count_matches_interval_subtotal(app):
    """/audit/handover/<hid>/items 沒有 status 篩選，永遠列出該區間全部單據；
    /audit/summary 的區間小計不能漏算已被會計動過(reconciled/rejected)的單，
    否則畫面會出現「有明細、小計卻是 0」的自相矛盾。"""
    mgr_id, emp_id, acct_id, sid, cat_id = _seed(app)
    bd = date(2026, 7, 8)
    with app.app_context():
        e1 = _audited(sid, emp_id, mgr_id, 100, bd)
        e2 = _audited(sid, emp_id, mgr_id, 50, bd)
        db.session.add_all([e1, e2]); db.session.commit()
        e1_id, e2_id = e1.id, e2.id

    mgr = _mgr_client(app, mgr_id)
    r = mgr.post("/audit/handover", json={"type": "shift"}).get_json()
    assert r["status"] == "ok" and r["count"] == 2
    hid = r["handover_id"]

    acct = _acct_client(app, acct_id)
    assert acct.post(f"/reconcile/{e1_id}/approve").status_code == 200
    assert acct.post(f"/reconcile/{e2_id}/reject", json={"reason": "測試"}).status_code == 200

    items_body = mgr.get(f"/audit/handover/{hid}/items").get_json()
    assert len(items_body["items"]) == 2, "handover_items 不篩 status，應仍列出兩筆"

    summary_body = mgr.get("/audit/summary").get_json()
    interval = [i for i in summary_body["intervals"] if i["handover_id"] == hid][0]
    assert interval["count"] == 2
    assert interval["subtotal"] == 150.0, (
        "有兩筆明細卻小計不等於 150 —— 明細筆數與小計自相矛盾"
    )


def test_expense_reconciled_before_handover_close_still_gets_swept(app):
    """會計在主管結班之前就核銷的單：交班時仍要被掃到、拿到 handover_id
    （之前的 bug：一旦不是 audited，handover 掃描永遠不會再碰它，永久漏編班別）。"""
    mgr_id, emp_id, acct_id, sid, cat_id = _seed(app)
    bd = date(2026, 7, 8)
    with app.app_context():
        e = _audited(sid, emp_id, mgr_id, 100, bd)
        db.session.add(e); db.session.commit()
        eid = e.id

    acct = _acct_client(app, acct_id)
    assert acct.post(f"/reconcile/{eid}/approve").status_code == 200
    with app.app_context():
        e = db.session.get(Expense, eid)
        assert e.status == "reconciled"
        assert e.handover_id is None   # 核銷當下主管還沒結班

    mgr = _mgr_client(app, mgr_id)
    r = mgr.post("/audit/handover", json={"type": "shift"}).get_json()
    assert r["status"] == "ok" and r["count"] == 1

    with app.app_context():
        e = db.session.get(Expense, eid)
        assert e.handover_id == r["handover_id"], (
            "會計提早核銷的單，主管結班時應該被掃到並拿到 handover_id"
        )


def test_manual_entry_not_swept_even_after_accountant_role_changed(app):
    """manual 單的排除依據不能綁在「audited_by 這個人現在是不是 accountant」上：
    User.role 是可變的（/admin/users/<id>/role）。會計帳號一改角色，歷史 manual 單
    就會突然變成可掃描 —— 一筆回溯到幾個月前的補帳會被掃進今天的班別，
    污染該班現金小計。判別依據必須是資料本身（沒經過主管打勾 → audited_at IS NULL）。"""
    mgr_id, emp_id, acct_id, sid, cat_id = _seed(app)
    old_bd = date(2026, 6, 1)     # 回溯數月的補帳
    today_bd = date(2026, 7, 8)

    # 手動先建好 old_bd 所在期間、給遙遠未來的 lock_at：這裡要測的是「回溯到不同期間的
    # manual 單不受角色變動影響」，跟該期間本身鎖了沒無關（那個由 C1/test_period_gate.py
    # 專門測）。若讓 manual() 內部用預設 lock_offset 建期，這期早就因為真實時鐘走到現在
    # （currentDate 已過 2026-06 期的 lock_at）被 effective_status 判成 closed，
    # manual() 會先被 period_closed 擋下、測試失真。
    with app.app_context():
        p = AccountingPeriod(label="2026-06", start_date=date(2026, 6, 1), end_date=date(2026, 6, 30),
                              lock_at=datetime.now(timezone.utc) + timedelta(days=400), status="open")
        db.session.add(p)
        db.session.commit()

    acct = _acct_client(app, acct_id)
    r = acct.post("/reconcile/manual", json={
        "store_id": sid, "business_date": old_bd.isoformat(),
        "summary": "六月漏帳", "amount": 9999, "category_id": cat_id,
    })
    assert r.status_code == 200
    manual_id = r.get_json()["id"]

    # 事後把該會計帳號的角色改掉（super_admin 在 /admin/users/<id>/role 做得到）
    with app.app_context():
        u = db.session.get(User, acct_id)
        u.role = "employee"
        db.session.commit()

    mgr = _mgr_client(app, mgr_id)
    # 只有 manual 單時，交班算空班（0 筆可結），照樣成立但不能把 manual 掃進來
    r0 = mgr.post("/audit/handover", json={"type": "shift"})
    assert r0.status_code == 200, "空班也應能交班/結班"
    assert r0.get_json()["count"] == 0, "只有 manual 單時不該有任何單被掃進班別"
    with app.app_context():
        assert db.session.get(Expense, manual_id).handover_id is None

    # 今天真的有一筆主管打勾的單 → 結班只該掃到那一筆
    with app.app_context():
        real = _audited(sid, emp_id, mgr_id, 80, today_bd)
        db.session.add(real); db.session.commit()
        real_id = real.id

    body = mgr.post("/audit/handover", json={"type": "shift"}).get_json()
    assert body["status"] == "ok" and body["count"] == 1
    with app.app_context():
        assert db.session.get(Expense, real_id).handover_id == body["handover_id"]
        assert db.session.get(Expense, manual_id).handover_id is None, (
            "會計角色被改掉後，歷史 manual 單仍不該被交接班掃描收編"
        )


def test_manual_entry_absent_from_open_items_and_summary(app):
    """manual 單不能進主管的「未歸班」清單：它永遠不會被交班掃描清掉
    （唯一會清掉它的地方正是排除它的地方），會變成永遠關不掉的一列，
    而且 /audit/summary 的 open 小計與 day_total 會被永久灌水。"""
    mgr_id, emp_id, acct_id, sid, cat_id = _seed(app)
    bd = date(2026, 7, 8)

    acct = _acct_client(app, acct_id)
    r = acct.post("/reconcile/manual", json={
        "store_id": sid, "business_date": bd.isoformat(),
        "summary": "上期漏帳", "amount": 500, "category_id": cat_id,
    })
    assert r.status_code == 200

    mgr = _mgr_client(app, mgr_id)
    open_body = mgr.get("/audit/open-items").get_json()
    assert open_body["items"] == [], "manual 單不該出現在主管的未歸班清單"

    summary_body = mgr.get("/audit/summary").get_json()
    assert summary_body["open"]["count"] == 0
    assert summary_body["open"]["subtotal"] == 0.0, "manual 單不該灌進 open 小計"
    assert summary_body["day_total"] == 0.0, "manual 單不該灌進 day_total"


def test_manual_entry_rejected_by_accountant_still_not_swept(app):
    """manual 單被會計自己退回（reconciled → rejected）後，status 落在 CHECKED_STATUSES 裡，
    但它依然沒經過主管打勾，仍不該被交接班掃到、也不該進未歸班清單。"""
    mgr_id, emp_id, acct_id, sid, cat_id = _seed(app)
    bd = date(2026, 7, 8)

    acct = _acct_client(app, acct_id)
    manual_id = acct.post("/reconcile/manual", json={
        "store_id": sid, "business_date": bd.isoformat(),
        "summary": "打錯的補帳", "amount": 500, "category_id": cat_id,
    }).get_json()["id"]
    # /reconcile/<id>/reject 現在會擋自建單（audited_at IS NULL）409 not_rejectable
    # （spec 2026-07-31-accountant-reconcile-adjustments-design.md 問題①）。
    # 這裡直接改 DB 狀態模擬「已被誤退回的自建單」這種舊資料狀況，驗證交接班掃描
    # 這道安全網仍然把它排除在外（manual 恆無 audited_at）。
    with app.app_context():
        e = db.session.get(Expense, manual_id)
        e.status = "rejected"
        e.reject_reason = "key 錯"
        db.session.commit()

    mgr = _mgr_client(app, mgr_id)
    assert mgr.get("/audit/open-items").get_json()["items"] == []
    with app.app_context():
        real = _audited(sid, emp_id, mgr_id, 80, bd)
        db.session.add(real); db.session.commit()
    body = mgr.post("/audit/handover", json={"type": "shift"}).get_json()
    assert body["count"] == 1
    with app.app_context():
        assert db.session.get(Expense, manual_id).handover_id is None


def test_manual_entry_absent_from_manager_summary_and_never_swept_by_handover(app):
    """會計自建 manual 單：不算主管的班別總表（那是結班批次彙整，manual 單不屬於任何一次
    結班/交班，跟其他已打勾單一樣走 audited_at IS NOT NULL 過濾，manual 恆無 audited_at）；
    manual 單仍在會計核銷頁可見，只是不進主管 /audit/by-date。它也沒經過主管打勾/交接班，
    handover_id 應該永遠維持 NULL —— 不能被之後任何一次 handover 交班掃描誤收編（那樣會讓
    一筆跟這班無關的錢混進某個班別的小計）。

    這裡刻意先建一次結班，讓 bd 這天真的解析到一個「會納入 handover_id=NULL 已打勾單」的
    區間（current/open 區間），並讓同店一筆真的 audited 單落在該區間——只斷言 total==0
    不夠：若該日期本來就對不到任何區間（史上無結班時只有「今天」一個 current 區間），
    誤刪 `audited_at.isnot(None)` 這道 filter 這測試仍會通過，等於沒鎖住排除 manual 的
    行為。改成「真的 audited 單出現、manual 不出現」才會在 filter 被誤刪時抓到
    （manual 混進來會讓 total 從 80 變 580）。"""
    mgr_id, emp_id, acct_id, sid, cat_id = _seed(app)
    bd = date(2026, 7, 8)

    acct = _acct_client(app, acct_id)
    r = acct.post("/reconcile/manual", json={
        "store_id": sid, "business_date": bd.isoformat(),
        "summary": "上期漏帳", "amount": 500, "category_id": cat_id,
    })
    assert r.status_code == 200
    manual_id = r.get_json()["id"]
    with app.app_context():
        m = db.session.get(Expense, manual_id)
        assert m.status == "reconciled"
        assert m.handover_id is None

    with app.app_context():
        # 結一次班：closed_at 台灣日期＝bd（7/8 10:00 TW）→ current 區間 label＝bd，
        # 讓 date=bd 真的對到一個會查 handover_id IS NULL 已打勾單的區間。
        h = Handover(store_id=sid, closed_at=datetime(2026, 7, 8, 2, 0, tzinfo=timezone.utc),
                     closed_by=mgr_id, type="day")
        db.session.add(h); db.session.commit()
        # 同店一筆真的被主管打勾、尚未歸班的單——會落進上面那個 current 區間的 open block，
        # 之後也是後半段交班要掃到的那筆（同一筆，語意連貫：它先出現在總表，再被結班收編）。
        real = _audited(sid, emp_id, mgr_id, 80, bd)
        db.session.add(real); db.session.commit()
        real_id = real.id

    mgr = _mgr_client(app, mgr_id)
    body = mgr.get(f"/audit/by-date?date={bd.isoformat()}").get_json()
    assert body["total"] == 80.0
    assert body["count"] == 1
    item_ids = [it["id"] for shift in body["shifts"] for it in shift["items"]]
    assert real_id in item_ids
    assert manual_id not in item_ids

    # 交班掃描：只有那筆真的 audited 的單該被掃到；manual 單即使同店同天，也不該被
    # 一起掃進這個班別。
    r2 = mgr.post("/audit/handover", json={"type": "shift"}).get_json()
    assert r2["status"] == "ok" and r2["count"] == 1, "只有那筆真的 audited 的單該被掃到"

    with app.app_context():
        assert db.session.get(Expense, real_id).handover_id == r2["handover_id"]
        assert db.session.get(Expense, manual_id).handover_id is None, (
            "manual 單不該被交接班掃描誤收編，handover_id 應維持 NULL"
        )
