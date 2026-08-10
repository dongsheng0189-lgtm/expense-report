"""主管無單據建帳（POST /audit/manual-entry）。

日期一律相對於「現在的台灣日期」算，不寫死——本專案有一批 hardcode 日期的測試
會隨日曆漂移，同一個坑不再踩。需要「已封月的帳務日」時自己佈置 AccountingPeriod。
"""
import time
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense, AccountingPeriod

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
