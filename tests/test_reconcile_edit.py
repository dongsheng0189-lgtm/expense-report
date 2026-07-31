import time
from datetime import datetime, timezone, date
from decimal import Decimal
import pytest
from app.extensions import db
from app.models import Store, User, Device, Expense, AuditLog, Category
from app.periods.service import get_or_create_period

# 登入/建單 helper 照 tests/test_reconcile_approve.py 現成寫法


def _set_session(client, uid):
    client.set_cookie("device_uid", "dev1")
    with client.session_transaction() as sess:
        sess["user_id"] = uid
        sess["_last_request_at"] = int(time.time())


def login_accountant(client, app):
    with app.app_context():
        uid = User.query.filter_by(role="accountant").first().id
    _set_session(client, uid)


@pytest.fixture
def seeded(app):
    with app.app_context():
        db.create_all()
        s1 = Store(name="A店", code="A")
        db.session.add(s1)
        db.session.commit()

        emp = User(name="員工A", role="employee", store_id=s1.id)
        emp.set_password("0000")
        mgr = User(name="主管A", role="manager", store_id=s1.id)
        mgr.set_password("0000")
        acct = User(name="會計", role="accountant")  # 跨店角色，不吃 store_id
        acct.set_password("0000")
        dev = Device(client_uid="dev1", store_id=s1.id, is_approved=True)
        cat1 = Category(name="文具", level=1)
        cat2 = Category(name="清潔用品", level=1)
        db.session.add_all([emp, mgr, acct, dev, cat1, cat2])
        db.session.commit()

        # pending() 現在預設只顯示「當期」單，所以測試單要掛上對應期間（Task 9）。
        bd = date(2026, 7, 7)
        period = get_or_create_period(bd)
        db.session.commit()

        now = datetime.now(timezone.utc)
        # audited_at 有值＝真的走過主管 /audit/<id>/check 打勾（判別關鍵，見 spec
        # 2026-07-31-accountant-reconcile-adjustments-design.md）——主管核准單，
        # 會計只能改分類、不能改金額。
        audited = Expense(store_id=s1.id, created_by=emp.id, status="audited",
                           created_at=now, business_date=bd, period_id=period.id,
                           amount=Decimal("200"), amount_parse_ok=True, submitted_at=now,
                           category_id=cat1.id, audited_by=mgr.id, audited_at=now)
        submitted = Expense(store_id=s1.id, created_by=emp.id, status="submitted",
                             created_at=now, business_date=bd, period_id=period.id,
                             amount=Decimal("50"), amount_parse_ok=True, submitted_at=now,
                             category_id=cat1.id)
        reconciled = Expense(store_id=s1.id, created_by=emp.id, status="reconciled",
                              created_at=now, business_date=bd, period_id=period.id,
                              amount=Decimal("120"), amount_parse_ok=True, submitted_at=now,
                              reconciled_by=acct.id, reconciled_at=now, category_id=cat1.id,
                              audited_by=mgr.id, audited_at=now)
        rejected = Expense(store_id=s1.id, created_by=emp.id, status="rejected",
                            created_at=now, business_date=bd, period_id=period.id,
                            amount=Decimal("80"), amount_parse_ok=True, submitted_at=now,
                            reject_reason="金額不符", category_id=cat1.id)
        # 會計自建單（/reconcile/manual）：audited_at 一律 NULL，從沒經主管打勾。
        # 金額+分類都可由會計自己改。
        manual = Expense(store_id=s1.id, created_by=acct.id, status="reconciled",
                          created_at=now, business_date=bd, period_id=period.id,
                          amount=Decimal("300"), amount_parse_ok=True, submitted_at=now,
                          reconciled_by=acct.id, reconciled_at=now, category_id=cat1.id,
                          is_no_receipt=True, is_modified_by_user=True)
        db.session.add_all([audited, submitted, reconciled, rejected, manual])
        db.session.commit()
        result = {
            "audited_id": audited.id,
            "submitted_id": submitted.id,
            "reconciled_id": reconciled.id,
            "rejected_id": rejected.id,
            "manual_id": manual.id,
            "cat1_id": cat1.id,
            "cat2_id": cat2.id,
        }
    return result


@pytest.fixture
def audited_id(seeded):
    return seeded["audited_id"]


@pytest.fixture
def submitted_id(seeded):
    return seeded["submitted_id"]


@pytest.fixture
def reconciled_id(seeded):
    return seeded["reconciled_id"]


@pytest.fixture
def rejected_id(seeded):
    return seeded["rejected_id"]


@pytest.fixture
def manual_id(seeded):
    return seeded["manual_id"]


@pytest.fixture
def cat_id(seeded):
    return seeded["cat2_id"]


# ---------- ② 主管核准單（audited_at 有值）：只能改分類、不能改金額 ----------

def test_manager_audited_edit_category_only_succeeds(client, app, audited_id, cat_id):
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{audited_id}", json={"category_id": cat_id})
    assert r.status_code == 200
    with app.app_context():
        e = db.session.get(Expense, audited_id)
        assert e.category_id == cat_id


def test_manager_audited_edit_amount_blocked(client, app, audited_id):
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{audited_id}", json={"amount": 999})
    assert r.status_code == 409
    assert r.get_json()["message"] == "amount_not_editable"
    with app.app_context():
        e = db.session.get(Expense, audited_id)
        assert float(e.amount) == 200.0


def test_manager_audited_edit_amount_and_category_together_blocked_category_unchanged(
        client, app, audited_id, cat_id):
    """帶 amount 的請求即便同時帶了 category_id 也整個不套用——不能讓分類悄悄改掉、
    只擋金額（spec：不套用，不是「只套用允許的欄位」）。"""
    login_accountant(client, app)
    before_cat = None
    with app.app_context():
        before_cat = db.session.get(Expense, audited_id).category_id
    r = client.patch(f"/reconcile/{audited_id}", json={"amount": 999, "category_id": cat_id})
    assert r.status_code == 409
    assert r.get_json()["message"] == "amount_not_editable"
    with app.app_context():
        e = db.session.get(Expense, audited_id)
        assert float(e.amount) == 200.0
        assert e.category_id == before_cat


def test_manager_audited_reconciled_edit_amount_blocked(client, app, reconciled_id):
    """已核銷（reconciled）的主管核准單一樣鎖金額——「核銷」不代表金額鎖解除，
    要改帳仍得先退回給主管。"""
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{reconciled_id}", json={"amount": 150})
    assert r.status_code == 409
    assert r.get_json()["message"] == "amount_not_editable"
    with app.app_context():
        e = db.session.get(Expense, reconciled_id)
        assert float(e.amount) == 120.0


# ---------- 會計自建單（audited_at 空）：金額 + 分類都可改 ----------

def test_manual_edit_amount_and_category(client, app, manual_id, cat_id):
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{manual_id}", json={"amount": -250, "category_id": cat_id})
    assert r.status_code == 200
    with app.app_context():
        e = db.session.get(Expense, manual_id)
        assert float(e.amount) == -250.0
        assert e.category_id == cat_id


def test_manual_reconciled_edit_amount_allowed(client, app, manual_id):
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{manual_id}", json={"amount": 150})
    assert r.status_code == 200
    with app.app_context():
        e = db.session.get(Expense, manual_id)
        assert float(e.amount) == 150.0


def test_edit_writes_log(client, app, manual_id):
    login_accountant(client, app)
    client.patch(f"/reconcile/{manual_id}", json={"amount": 999})
    with app.app_context():
        actions = [l.action for l in AuditLog.query.filter_by(expense_id=manual_id).all()]
        assert "edit" in actions


def test_edit_does_not_change_light(client, app, manual_id):
    login_accountant(client, app)
    before = client.get("/reconcile/pending").get_json()
    light_before = [i for g in before["groups"] for i in g["items"] if i["id"] == manual_id][0]["light"]
    client.patch(f"/reconcile/{manual_id}", json={"amount": 777})
    after = client.get("/reconcile/pending").get_json()
    light_after = [i for g in after["groups"] for i in g["items"] if i["id"] == manual_id][0]["light"]
    assert light_after == light_before


def test_edit_zero_rejected(client, app, manual_id):
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{manual_id}", json={"amount": 0})
    assert r.status_code == 400
    assert r.get_json()["message"] == "amount_zero"


def test_edit_negative_amount_ok(client, app, manual_id):
    """負數金額全端合法（會計沖銷可能是負的）。"""
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{manual_id}", json={"amount": -1})
    assert r.status_code == 200
    with app.app_context():
        e = db.session.get(Expense, manual_id)
        assert float(e.amount) == -1.0


def test_edit_submitted_not_editable(client, app, submitted_id):
    """submitted 還沒經過主管稽核，不在會計可視/可編輯狀態內。"""
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{submitted_id}", json={"amount": 100})
    assert r.status_code == 409
    assert r.get_json()["message"] == "not_editable"


def test_edit_rejected_not_editable(client, app, rejected_id):
    """rejected 要先由主管改回 audited 才能再進會計流程，會計不能直接改。"""
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{rejected_id}", json={"amount": 100})
    assert r.status_code == 409
    assert r.get_json()["message"] == "not_editable"


def test_edit_nonexistent_404(client, app, audited_id):
    login_accountant(client, app)
    r = client.patch("/reconcile/999999", json={"amount": 100})
    assert r.status_code == 404


def test_edit_does_not_set_modified_by_user_or_manager_flags(client, app, manual_id):
    """會計改動只留 audit_log 軌跡，不能牽動 is_modified_by_user/is_modified_by_manager
    —— 那兩個旗標分別驅動員工/主管端的燈號語意，不該被會計端動作誤觸發。"""
    with app.app_context():
        e = db.session.get(Expense, manual_id)
        before_user_flag = e.is_modified_by_user
        before_manager_flag = getattr(e, "is_modified_by_manager", None)
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{manual_id}", json={"amount": 321, "category_id": None})
    assert r.status_code == 200
    with app.app_context():
        e = db.session.get(Expense, manual_id)
        assert e.is_modified_by_user == before_user_flag
        assert getattr(e, "is_modified_by_manager", None) == before_manager_flag


# ---------- I1 回歸：_valid_category_id 沒做型別防護 → dict/list/非數字字串會 500 ----------
# 這些測試只帶 category_id（不帶 amount），主管核准單（audited_id）的金額鎖不會觸發，
# 分類仍可正常改——沿用 audited_id 驗證「分類編輯不受金額鎖影響」。

def test_edit_category_id_dict_not_500(client, app, audited_id):
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{audited_id}", json={"category_id": {"a": 1}})
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(Expense, audited_id).category_id is None


def test_edit_category_id_list_not_500(client, app, audited_id):
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{audited_id}", json={"category_id": [1]})
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(Expense, audited_id).category_id is None


def test_edit_category_id_non_numeric_string_clears(client, app, audited_id):
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{audited_id}", json={"category_id": "abc"})
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(Expense, audited_id).category_id is None


def test_edit_category_id_bool_clears(client, app, audited_id):
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{audited_id}", json={"category_id": True})
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(Expense, audited_id).category_id is None


def test_edit_category_id_none_clears(client, app, audited_id):
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{audited_id}", json={"category_id": None})
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(Expense, audited_id).category_id is None


def test_edit_category_id_valid_id_still_works(client, app, audited_id, cat_id):
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{audited_id}", json={"category_id": cat_id})
    assert r.status_code == 200
    with app.app_context():
        assert db.session.get(Expense, audited_id).category_id == cat_id


def test_unauthenticated_401(client, app, audited_id):
    r = client.patch(f"/reconcile/{audited_id}", json={"amount": 100})
    assert r.status_code == 401


def _light_of(payload, eid):
    return [i for g in payload["groups"] for i in g["items"] if i["id"] == eid][0]["light"]


@pytest.fixture
def bad_amount_id(seeded, app):
    """已 audited 且真的走過主管打勾（audited_at 有值）但 amount_parse_ok=False
    （例如主管把金額清空後仍放行）—— 燈號應為 red。這種主管核准單金額已鎖
    （spec②），會計不能自己修正，只能退回給主管。"""
    with app.app_context():
        s1 = Store.query.first()
        emp = User.query.filter_by(role="employee").first()
        mgr = User.query.filter_by(role="manager").first()
        bd = date(2026, 7, 7)
        period = get_or_create_period(bd)
        now = datetime.now(timezone.utc)
        e = Expense(store_id=s1.id, created_by=emp.id, status="audited",
                    created_at=now, business_date=bd, period_id=period.id,
                    amount=None, amount_parse_ok=False, submitted_at=now,
                    category_id=seeded["cat1_id"], audited_by=mgr.id, audited_at=now)
        db.session.add(e)
        db.session.commit()
        return e.id


def test_edit_manager_audited_bad_amount_edit_blocked_must_reject(client, app, bad_amount_id):
    """主管核准單即便金額爛掉（amount_parse_ok=False、red 燈），會計也不能自己動金額
    ——只能退回給主管改。這是 spec② 取代舊行為（會計直接修正）的核心斷言。"""
    login_accountant(client, app)
    before = client.get("/reconcile/pending").get_json()
    assert _light_of(before, bad_amount_id) == "red"

    r = client.patch(f"/reconcile/{bad_amount_id}", json={"amount": 500})
    assert r.status_code == 409
    assert r.get_json()["message"] == "amount_not_editable"
    with app.app_context():
        e = db.session.get(Expense, bad_amount_id)
        assert e.amount is None
        assert e.amount_parse_ok is False

    after = client.get("/reconcile/pending").get_json()
    assert _light_of(after, bad_amount_id) == "red"


@pytest.fixture
def bad_amount_manual_id(seeded, app):
    """會計自建單（audited_at 空）本身 amount_parse_ok=False 的邊角情況——
    這種單金額未鎖，會計應該可以自己補上合法金額、燈號跟著轉綠。"""
    with app.app_context():
        s1 = Store.query.first()
        acct = User.query.filter_by(role="accountant").first()
        bd = date(2026, 7, 7)
        period = get_or_create_period(bd)
        now = datetime.now(timezone.utc)
        e = Expense(store_id=s1.id, created_by=acct.id, status="reconciled",
                    created_at=now, business_date=bd, period_id=period.id,
                    amount=None, amount_parse_ok=False, submitted_at=now,
                    category_id=seeded["cat1_id"], is_no_receipt=True,
                    reconciled_by=acct.id, reconciled_at=now)
        db.session.add(e)
        db.session.commit()
        return e.id


def test_edit_fixes_bad_amount_parse_ok_and_clears_red_light(client, app, bad_amount_manual_id):
    """會計把自建單 amount_parse_ok=False 的爛單補上合法金額後，
    amount_parse_ok 要跟著轉 True、燈號不再是 red —— 這是這行程式碼存在的理由。"""
    login_accountant(client, app)
    before = client.get("/reconcile/pending").get_json()
    assert _light_of(before, bad_amount_manual_id) == "red"

    r = client.patch(f"/reconcile/{bad_amount_manual_id}", json={"amount": 500})
    assert r.status_code == 200
    with app.app_context():
        e = db.session.get(Expense, bad_amount_manual_id)
        assert e.amount_parse_ok is True

    after = client.get("/reconcile/pending").get_json()
    assert _light_of(after, bad_amount_manual_id) != "red"


def test_edit_null_amount_sets_parse_ok_false_and_red_light(client, app, manual_id):
    """會計把金額清空（amount: null）時，amount_parse_ok 要跟著變 False、
    燈號轉 red —— 不能留下 amount=None 但 amount_parse_ok=True 的失真狀態。"""
    login_accountant(client, app)
    r = client.patch(f"/reconcile/{manual_id}", json={"amount": None})
    assert r.status_code == 200
    with app.app_context():
        e = db.session.get(Expense, manual_id)
        assert e.amount is None
        assert e.amount_parse_ok is False

    after = client.get("/reconcile/pending").get_json()
    assert _light_of(after, manual_id) == "red"
