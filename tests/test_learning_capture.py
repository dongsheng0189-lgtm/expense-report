import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Category
from app.models.keyword_category_stat import KeywordCategoryStat
from app.learning import service


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
    yield app


class _Exp:
    """最小假 expense：只提供 record_reconciled 讀的欄位。"""
    def __init__(self, category_id, items, is_no_receipt=False):
        self.category_id = category_id
        self.is_no_receipt = is_no_receipt
        self.ocr_raw = {"items": items}


def test_capture_upserts_and_increments(app):
    with app.app_context():
        c = Category(name="食品", level=1, sort=0); db.session.add(c); db.session.commit()
        service.record_reconciled(_Exp(c.id, ["牛肉", "青菜"])); db.session.commit()
        service.record_reconciled(_Exp(c.id, ["牛肉"])); db.session.commit()
        beef = KeywordCategoryStat.query.filter_by(keyword="牛肉", category_id=c.id).one()
        veg = KeywordCategoryStat.query.filter_by(keyword="青菜", category_id=c.id).one()
        assert beef.count == 2 and veg.count == 1


def test_capture_skips(app):
    with app.app_context():
        c = Category(name="食品", level=1, sort=0); db.session.add(c); db.session.commit()
        service.record_reconciled(_Exp(None, ["牛肉"]))                  # 無分類
        service.record_reconciled(_Exp(c.id, []))                        # 無 items
        service.record_reconciled(_Exp(c.id, ["  "]))                    # 空關鍵詞
        service.record_reconciled(_Exp(c.id, ["牛肉"], is_no_receipt=True))  # 無收據
        db.session.commit()
        assert KeywordCategoryStat.query.count() == 0


def test_capture_dedupes_within_one_expense(app):
    with app.app_context():
        c = Category(name="食品", level=1, sort=0); db.session.add(c); db.session.commit()
        service.record_reconciled(_Exp(c.id, ["牛肉", "牛肉"])); db.session.commit()
        assert KeywordCategoryStat.query.filter_by(keyword="牛肉").one().count == 1


def _make_accountant_client(app, acct_id):
    import time
    c = app.test_client()
    c.set_cookie("device_uid", "devA")
    with c.session_transaction() as s:
        s["user_id"] = acct_id; s["_last_request_at"] = int(time.time())
    return c


# ---------- ④ 學習只在「會計編輯分類」時收錄（spec 2026-07-31-accountant-
# reconcile-adjustments-design.md 問題④）：approve/approve-batch 不再捕捉；
# edit() 帶 category_id 且新值≠舊值才收錄。 ----------

def test_approve_does_not_capture_learning(app):
    """核銷（單筆 approve）不再捕捉學習——一鍵核銷不該把沒調整過分類的單也灌進去。"""
    from app.models import Store, User, Expense
    from datetime import datetime, timezone
    with app.app_context():
        c = Category(name="食品", level=1, sort=0)
        store = Store(name="A", code="A")
        acct = User(name="會計", role="accountant", store_id=None)
        acct.set_password("111111")
        db.session.add_all([c, store, acct]); db.session.commit()
        e = Expense(store_id=store.id, created_by=acct.id,
                    created_at=datetime.now(timezone.utc), status="audited",
                    category_id=c.id, ocr_raw={"items": ["牛肉"]})
        db.session.add(e); db.session.commit()
        eid = e.id
        acct_id = acct.id  # 出了 app_context 物件會 detach，先在 context 內取值
    c2 = _make_accountant_client(app, acct_id)
    r = c2.post(f"/reconcile/{eid}/approve")
    assert r.status_code == 200
    with app.app_context():
        assert KeywordCategoryStat.query.count() == 0


def test_edit_category_change_captures_learning(app):
    """會計把分類從 A 改成不同的 B → 收錄新分類 + 該單關鍵詞。"""
    from app.models import Store, User, Expense
    from datetime import datetime, timezone
    with app.app_context():
        c1 = Category(name="食品", level=1, sort=0)
        c2 = Category(name="日用品", level=1, sort=1)
        store = Store(name="A", code="A")
        acct = User(name="會計", role="accountant", store_id=None)
        acct.set_password("111111")
        db.session.add_all([c1, c2, store, acct]); db.session.commit()
        e = Expense(store_id=store.id, created_by=acct.id,
                    created_at=datetime.now(timezone.utc), status="audited",
                    category_id=c1.id, ocr_raw={"items": ["牛肉"]})
        db.session.add(e); db.session.commit()
        eid, c2_id, acct_id = e.id, c2.id, acct.id
    c = _make_accountant_client(app, acct_id)
    r = c.patch(f"/reconcile/{eid}", json={"category_id": c2_id})
    assert r.status_code == 200
    with app.app_context():
        row = KeywordCategoryStat.query.filter_by(keyword="牛肉", category_id=c2_id).one()
        assert row.count == 1


def test_edit_category_unchanged_does_not_capture(app):
    """category_id 帶了但新值＝舊值（沒真的改）→ 不收錄。"""
    from app.models import Store, User, Expense
    from datetime import datetime, timezone
    with app.app_context():
        c1 = Category(name="食品", level=1, sort=0)
        store = Store(name="A", code="A")
        acct = User(name="會計", role="accountant", store_id=None)
        acct.set_password("111111")
        db.session.add_all([c1, store, acct]); db.session.commit()
        e = Expense(store_id=store.id, created_by=acct.id,
                    created_at=datetime.now(timezone.utc), status="audited",
                    category_id=c1.id, ocr_raw={"items": ["牛肉"]})
        db.session.add(e); db.session.commit()
        eid, c1_id, acct_id = e.id, c1.id, acct.id
    c = _make_accountant_client(app, acct_id)
    r = c.patch(f"/reconcile/{eid}", json={"category_id": c1_id})
    assert r.status_code == 200
    with app.app_context():
        assert KeywordCategoryStat.query.count() == 0


def test_edit_amount_only_does_not_capture(app):
    """只改金額（不帶 category_id）→ 不收錄。"""
    from app.models import Store, User, Expense
    from datetime import datetime, timezone
    with app.app_context():
        c1 = Category(name="食品", level=1, sort=0)
        store = Store(name="A", code="A")
        acct = User(name="會計", role="accountant", store_id=None)
        acct.set_password("111111")
        db.session.add_all([c1, store, acct]); db.session.commit()
        e = Expense(store_id=store.id, created_by=acct.id,
                    created_at=datetime.now(timezone.utc), status="audited",
                    amount=100, amount_parse_ok=True,
                    category_id=c1.id, ocr_raw={"items": ["牛肉"]})
        db.session.add(e); db.session.commit()
        eid, acct_id = e.id, acct.id
    c = _make_accountant_client(app, acct_id)
    # 這是會計自建單以外的一般單（audited_at 未設 → 這裡直接測 edit() 學習收錄邏輯
    # 本身，不牽涉②的金額鎖；只帶 amount，驗證「沒帶 category_id」不會誤觸發收錄）。
    r = c.patch(f"/reconcile/{eid}", json={"amount": 250})
    assert r.status_code == 200
    with app.app_context():
        assert KeywordCategoryStat.query.count() == 0


def test_edit_manual_expense_category_change_does_not_capture(app):
    """會計自建單（無 OCR items）改分類：record_reconciled 本就因無 items 跳過，
    不會誤收——即便新分類≠舊分類。"""
    from app.models import Store, User, Expense
    from datetime import datetime, timezone
    with app.app_context():
        c1 = Category(name="食品", level=1, sort=0)
        c2 = Category(name="日用品", level=1, sort=1)
        store = Store(name="A", code="A")
        acct = User(name="會計", role="accountant", store_id=None)
        acct.set_password("111111")
        db.session.add_all([c1, c2, store, acct]); db.session.commit()
        now = datetime.now(timezone.utc)
        e = Expense(store_id=store.id, created_by=acct.id,
                    created_at=now, status="reconciled", is_no_receipt=True,
                    amount=100, amount_parse_ok=True,
                    reconciled_by=acct.id, reconciled_at=now,
                    category_id=c1.id)  # 無 ocr_raw：自建單特徵
        db.session.add(e); db.session.commit()
        eid, c2_id, acct_id = e.id, c2.id, acct.id
    c = _make_accountant_client(app, acct_id)
    r = c.patch(f"/reconcile/{eid}", json={"category_id": c2_id})
    assert r.status_code == 200
    with app.app_context():
        assert KeywordCategoryStat.query.count() == 0
