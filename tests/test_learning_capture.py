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


def test_reconcile_hook_records(app):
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
    c2 = app.test_client()
    c2.set_cookie("device_uid", "devA")
    import time
    with c2.session_transaction() as s:
        s["user_id"] = acct_id; s["_last_request_at"] = int(time.time())
    r = c2.post(f"/reconcile/{eid}/approve")
    assert r.status_code == 200
    with app.app_context():
        assert KeywordCategoryStat.query.filter_by(keyword="牛肉").one().count == 1
