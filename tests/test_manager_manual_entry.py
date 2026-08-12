"""主管無單據建帳（POST /audit/manual-entry）。

日期一律相對於「現在的台灣日期」算，不寫死——本專案有一批 hardcode 日期的測試
會隨日曆漂移，同一個坑不再踩。需要「已封月的帳務日」時自己佈置 AccountingPeriod。
"""
import time
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense, AccountingPeriod, Handover

_TW = timezone(timedelta(hours=8))


def _tw_today():
    """台灣當下日期；帳務日／單號都依台灣日曆日。"""
    return datetime.now(_TW).date()


def _seed(app):
    """回 (store_id, mgr_id, emp_id, sa_id)。conftest 不建任何資料，每個測試自己佈置。"""
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        mgr = User(name="mgr", role="manager", store_id=s.id); mgr.set_password("1234")
        emp = User(name="emp", role="employee", store_id=s.id); emp.set_password("1234")
        # 跨店角色（經理/會計）store_id 為 NULL，刻意不綁店
        sa = User(name="boss", role="super_admin", store_id=None); sa.set_password("1234")
        dev = Device(client_uid="dev1", store_id=s.id, is_approved=True)
        db.session.add_all([mgr, emp, sa, dev]); db.session.commit()
        return s.id, mgr.id, emp.id, sa.id


def _client(app, uid):
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    with c.session_transaction() as sess:
        sess["user_id"] = uid; sess["_last_request_at"] = int(time.time())
    return c


def test_manager_entry_is_submitted_and_flagged(app):
    """主管建的單直接進待稽核（submitted），並標記 is_manager_entry。
    使用者要求主管自己再打勾確認一次，所以不預設成 audited。"""
    store_id, mgr_id, _, _ = _seed(app)
    bd = _tw_today()
    c = _client(app, mgr_id)
    r = c.post("/audit/manual-entry", json={
        "business_date": bd.isoformat(), "amount": "500", "summary": "計程車",
        "reason": "沒收據", "note": "客戶送醫",
    })
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        e = db.session.get(Expense, r.get_json()["id"])
        assert e.status == "submitted"
        assert e.is_manager_entry is True
        assert e.is_no_receipt is True
        assert e.store_id == store_id
        assert e.business_date == bd
        assert e.audited_at is None and e.audited_by is None   # 還沒打勾
        assert e.handover_id is None                           # 歸班由打勾之後決定
        assert e.day_seq is not None                           # 單號要編出來
        assert e.period_id is not None
        assert float(e.amount) == 500.0
        assert e.summary == "計程車"
        assert e.no_receipt_reason == "沒收據"
        assert e.note == "客戶送醫"


def test_normal_expense_defaults_to_not_manager_entry(app):
    """新欄位的 default：一般（員工）單一定是 False，複查區才不會被誤排除。"""
    store_id, _, emp_id, _ = _seed(app)
    with app.app_context():
        e = Expense(store_id=store_id, created_by=emp_id, status="submitted",
                    created_at=datetime.now(timezone.utc), business_date=_tw_today(),
                    amount=Decimal("100"))
        db.session.add(e); db.session.commit()
        assert db.session.get(Expense, e.id).is_manager_entry is False


def test_manager_entry_day_seq_continues_same_day(app):
    """單號依台灣日曆日續編：同店同帳務日已有 1 號，新建的要是 2 號。"""
    store_id, mgr_id, emp_id, _ = _seed(app)
    bd = _tw_today()
    with app.app_context():
        db.session.add(Expense(store_id=store_id, created_by=emp_id, status="submitted",
                               created_at=datetime.now(timezone.utc), business_date=bd,
                               day_seq=1, amount=Decimal("100")))
        db.session.commit()
    c = _client(app, mgr_id)
    r = c.post("/audit/manual-entry",
               json={"business_date": bd.isoformat(), "amount": "80"})
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(Expense, r.get_json()["id"]).day_seq == 2


def test_manager_entry_blocked_when_period_closed(app):
    """選到已封月的帳務日要擋下來，與既有封月閘一致（不放寬任何既有限制）。"""
    _, mgr_id, _, _ = _seed(app)
    bd = _tw_today() - timedelta(days=40)
    with app.app_context():
        db.session.add(AccountingPeriod(
            label="closed", start_date=bd - timedelta(days=3), end_date=bd + timedelta(days=3),
            lock_at=datetime.now(timezone.utc) - timedelta(days=30), status="closed"))
        db.session.commit()
    c = _client(app, mgr_id)
    r = c.post("/audit/manual-entry",
               json={"business_date": bd.isoformat(), "amount": "500", "summary": "計程車"})
    assert r.status_code == 400
    assert "封月" in r.get_json()["message"]
    with app.app_context():
        assert Expense.query.count() == 0        # 沒有半張單被建出來


def test_employee_cannot_use_manager_entry(app):
    """這支端點只給主管/經理。"""
    _, _, emp_id, _ = _seed(app)
    c = _client(app, emp_id)
    r = c.post("/audit/manual-entry",
               json={"business_date": _tw_today().isoformat(), "amount": "500"})
    assert r.status_code == 403
    with app.app_context():
        assert Expense.query.count() == 0


def test_super_admin_must_specify_store(app):
    """經理（super_admin）store_id 為 NULL，不指定店別就建單會產生沒人看得到的孤兒單，
    所以必須明講店別。"""
    _, _, _, sa_id = _seed(app)
    c = _client(app, sa_id)
    r = c.post("/audit/manual-entry",
               json={"business_date": _tw_today().isoformat(), "amount": "500"})
    assert r.status_code == 400
    assert "store_id" in r.get_json()["message"]
    with app.app_context():
        assert Expense.query.count() == 0


def test_super_admin_entry_lands_in_given_store(app):
    """經理帶合法 store_id → 建單成功且落在該店。"""
    store_id, _, _, sa_id = _seed(app)
    c = _client(app, sa_id)
    r = c.post("/audit/manual-entry", json={
        "business_date": _tw_today().isoformat(), "amount": "500", "store_id": store_id})
    assert r.status_code == 200, r.get_json()
    with app.app_context():
        e = db.session.get(Expense, r.get_json()["id"])
        assert e.store_id == store_id and e.is_manager_entry is True


def test_super_admin_unknown_store_rejected(app):
    _, _, _, sa_id = _seed(app)
    c = _client(app, sa_id)
    r = c.post("/audit/manual-entry", json={
        "business_date": _tw_today().isoformat(), "amount": "500", "store_id": 99999})
    assert r.status_code == 400
    with app.app_context():
        assert Expense.query.count() == 0


def test_manager_entry_requires_valid_business_date_and_amount(app):
    """缺/壞欄位一律 400，不能落地半張單。"""
    _, mgr_id, _, _ = _seed(app)
    c = _client(app, mgr_id)
    bd = _tw_today().isoformat()
    assert c.post("/audit/manual-entry", json={"amount": "500"}).status_code == 400
    assert c.post("/audit/manual-entry",
                  json={"business_date": "2026-13-99", "amount": "500"}).status_code == 400
    assert c.post("/audit/manual-entry", json={"business_date": bd}).status_code == 400
    assert c.post("/audit/manual-entry",
                  json={"business_date": bd, "amount": "abc"}).status_code == 400
    assert c.post("/audit/manual-entry",
                  json={"business_date": bd, "amount": "500",
                        "note": "x" * 201}).status_code == 400
    with app.app_context():
        assert Expense.query.count() == 0


def test_manager_entry_rejects_future_business_date(app):
    """未來的帳務日要擋在後端。前端 <input type="date"> 的 max 只影響 :invalid 與日期
    選擇器 UI，本專案用 <button type="button"> + click handler 送出、沒有 form validation，
    桌面 Chrome 直接鍵入年份就能超過 max。放行的後果不只是多一張單：get_or_create_period
    會憑空生出一列未來期別，永久留在會計的月結管理與月報表下拉裡，且沒有任何 UI 刪得掉。"""
    _, mgr_id, _, _ = _seed(app)
    with app.app_context():
        before = AccountingPeriod.query.count()
    c = _client(app, mgr_id)
    bd = _tw_today() + timedelta(days=365)
    r = c.post("/audit/manual-entry",
               json={"business_date": bd.isoformat(), "amount": "500", "summary": "計程車"})
    assert r.status_code == 400
    assert r.get_json()["message"] == "business_date_future"
    with app.app_context():
        assert Expense.query.count() == 0
        assert AccountingPeriod.query.count() == before, "不可留下憑空生出的未來期別"


def test_manager_entry_allows_today_tw(app):
    """邊界：台灣今天仍要建得起來（別把上界擋過頭，UTC 判斷會在台灣凌晨誤殺今天）。"""
    _, mgr_id, _, _ = _seed(app)
    c = _client(app, mgr_id)
    r = c.post("/audit/manual-entry",
               json={"business_date": _tw_today().isoformat(), "amount": "500"})
    assert r.status_code == 200, r.get_json()


# ---- Task 5：主管建的回溯單打勾後補掛到已結的班 ----------------------------

def _closed_at_on(tw_day, hour):
    """tw_day 那個台灣日曆日的 hour 點（UTC）。時刻寫死在「當天之內」而不用
    now±Nh，才不會在台灣時間凌晨跑測試時滑到前一天去。"""
    return datetime(tw_day.year, tw_day.month, tw_day.day, hour, tzinfo=_TW).astimezone(timezone.utc)


def _add_handover(store_id, closed_by, closed_at, htype="day"):
    h = Handover(store_id=store_id, closed_at=closed_at, closed_by=closed_by, type=htype)
    db.session.add(h); db.session.commit()
    return h.id


def test_manager_entry_attaches_to_closed_shift_on_check(app):
    """帳務日對應的班已結 → 打勾當下就補掛上去，否則結班掃描（只掃 handover_id IS NULL）
    再也不會回頭收編它，這張單會永遠懸空。period_id 也要套用該班的期別。"""
    from app.periods.service import settlement_period_for
    store_id, mgr_id, _, _ = _seed(app)
    today = _tw_today()
    bd = today - timedelta(days=1)          # 帳務日＝昨天，對應「今天早上結的那班」
    with app.app_context():
        hid = _add_handover(store_id, mgr_id, _closed_at_on(today, 9))
    c = _client(app, mgr_id)
    eid = c.post("/audit/manual-entry",
                 json={"business_date": bd.isoformat(), "amount": "500",
                       "summary": "計程車"}).get_json()["id"]
    assert c.post(f"/audit/{eid}/check").status_code == 200
    with app.app_context():
        e = db.session.get(Expense, eid)
        assert e.status == "audited" and e.audited_at is not None
        assert e.handover_id == hid
        expect = settlement_period_for(bd, datetime.now(timezone.utc))
        assert e.period_id == expect.id


def test_manager_entry_waits_for_handover_when_shift_open(app):
    """帳務日的班還沒結 → 不要亂掛（尤其不能抓到別天的班），照常等結班收編。"""
    store_id, mgr_id, _, _ = _seed(app)
    today = _tw_today()
    with app.app_context():
        # 這班的帳務日是昨天，不是今天——today 的單不該被它收走
        _add_handover(store_id, mgr_id, _closed_at_on(today, 9))
    c = _client(app, mgr_id)
    eid = c.post("/audit/manual-entry",
                 json={"business_date": today.isoformat(), "amount": "500"}).get_json()["id"]
    assert c.post(f"/audit/{eid}/check").status_code == 200
    with app.app_context():
        assert db.session.get(Expense, eid).handover_id is None


def test_manager_entry_attaches_to_last_shift_of_that_day(app):
    """同一天結兩次班（早班/晚班）時掛最後一次（使用者已確認）。"""
    store_id, mgr_id, _, _ = _seed(app)
    today = _tw_today()
    bd = today - timedelta(days=1)
    with app.app_context():
        first = _add_handover(store_id, mgr_id, _closed_at_on(today, 8), htype="shift")
        second = _add_handover(store_id, mgr_id, _closed_at_on(today, 20))
    c = _client(app, mgr_id)
    eid = c.post("/audit/manual-entry",
                 json={"business_date": bd.isoformat(), "amount": "500"}).get_json()["id"]
    assert c.post(f"/audit/{eid}/check").status_code == 200
    with app.app_context():
        e = db.session.get(Expense, eid)
        assert e.handover_id == second and e.handover_id != first


def test_manager_entry_check_blocked_when_period_closed(app):
    """打勾時的封月閘對主管建的單一樣要生效。這是回歸測試，不需新增程式碼——
    它紅了代表補掛邏輯放到封月閘前面去了（已封月的單會先被掛上班別才被擋）。"""
    store_id, mgr_id, _, _ = _seed(app)
    today = _tw_today()
    bd = today - timedelta(days=1)
    with app.app_context():
        _add_handover(store_id, mgr_id, _closed_at_on(today, 9))   # 班已結，掛得上才有意義
    c = _client(app, mgr_id)
    eid = c.post("/audit/manual-entry",
                 json={"business_date": bd.isoformat(), "amount": "500"}).get_json()["id"]
    with app.app_context():
        # 建單到打勾之間才封月（建單時封月閘已在 manual_entry 擋過，這裡測的是打勾那道）
        e = db.session.get(Expense, eid)
        p = db.session.get(AccountingPeriod, e.period_id)
        p.status = "closed"; db.session.commit()
    r = c.post(f"/audit/{eid}/check")
    assert r.status_code == 409
    assert r.get_json()["message"] == "period_closed"
    with app.app_context():
        e = db.session.get(Expense, eid)
        assert e.status == "submitted" and e.audited_at is None
        assert e.handover_id is None


def test_manager_entry_ignores_shift_handover_after_day_close(app):
    """結班之後再按的交班，已經屬於「下一個營業日的當前班」（營業日邊界只由 type='day'
    切，見 app/audit/service.py::list_business_days）。回溯補掛必須掛在那天的**結班**上，
    不能掛到之後那次交班——2026-08-12 真機踩到：主管在 12 號下午結班（歸 11 號）後又交了
    一次班，接著補建 11 號的單，打勾後單子跑到 12 號、11 號反而看不到。"""
    store_id, mgr_id, _, _ = _seed(app)
    today = _tw_today()
    bd = today - timedelta(days=1)
    with app.app_context():
        day_hid = _add_handover(store_id, mgr_id, _closed_at_on(today, 14))          # 結班：歸 bd
        later_shift = _add_handover(store_id, mgr_id, _closed_at_on(today, 16), htype="shift")
    c = _client(app, mgr_id)
    eid = c.post("/audit/manual-entry",
                 json={"business_date": bd.isoformat(), "amount": "500"}).get_json()["id"]
    assert c.post(f"/audit/{eid}/check").status_code == 200
    with app.app_context():
        e = db.session.get(Expense, eid)
        assert e.handover_id == day_hid, "應掛在該營業日的結班上"
        assert e.handover_id != later_shift
    # 顯示端一起鎖：單子要出現在帳務日那天，不是隔天
    v = c.get(f"/audit/by-date?date={bd.isoformat()}").get_json()
    assert [i["id"] for sh in v["shifts"] for i in sh["items"]] == [eid]
    v2 = c.get(f"/audit/by-date?date={today.isoformat()}").get_json()
    assert eid not in [i["id"] for sh in v2["shifts"] for i in sh["items"]]
