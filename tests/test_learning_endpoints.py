import time
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Category, User, Store, Device
from app.models.keyword_category_stat import KeywordCategoryStat
from app.learning import service


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        store = Store(name="A", code="A")
        food = Category(name="食品", level=1, sort=0)
        acct = User(name="會計", role="accountant", store_id=None); acct.set_password("111111")
        emp = User(name="員工", role="employee", store_id=None); emp.set_password("222222")
        db.session.add_all([store, food, acct, emp]); db.session.commit()
        db.session.add(Device(client_uid="devA", is_approved=True, bound_user_id=acct.id))
        db.session.add(Device(client_uid="devE", is_approved=True, bound_user_id=emp.id))
        db.session.commit()
        app._ids = {"acct": acct.id, "emp": emp.id, "food": food.id}
    yield app


def _login(app, uid_name, dev):
    c = app.test_client(); c.set_cookie("device_uid", dev)
    with c.session_transaction() as s:
        s["user_id"] = app._ids[uid_name]; s["_last_request_at"] = int(time.time())
    return c


def test_endpoints_accountant_only(app):
    c = _login(app, "emp", "devE")
    assert c.get("/reconcile/learning").status_code == 403


def test_pin_creates_seed_and_resolves(app):
    c = _login(app, "acct", "devA")
    r = c.post("/reconcile/learning/pin", json={"keyword": "牛肉", "category_id": app._ids["food"]})
    assert r.status_code == 200
    with app.app_context():
        assert service.resolve_category("牛肉") == app._ids["food"]   # 種子立即生效


def test_pin_cancels_old_pin(app):
    c = _login(app, "acct", "devA")
    with app.app_context():
        other = Category(name="其他", level=1, sort=9); db.session.add(other); db.session.commit()
        oid = other.id
    c.post("/reconcile/learning/pin", json={"keyword": "牛肉", "category_id": app._ids["food"]})
    c.post("/reconcile/learning/pin", json={"keyword": "牛肉", "category_id": oid})
    with app.app_context():
        pins = KeywordCategoryStat.query.filter_by(keyword="牛肉", pinned=True).all()
        assert len(pins) == 1 and pins[0].category_id == oid


def test_delete_row_and_keyword(app):
    c = _login(app, "acct", "devA")
    fid = app._ids["food"]
    c.post("/reconcile/learning/pin", json={"keyword": "牛肉", "category_id": fid})
    resp = c.delete("/reconcile/learning/row", json={"keyword": "牛肉", "category_id": fid})
    assert resp.status_code == 200
    with app.app_context():
        assert KeywordCategoryStat.query.filter_by(keyword="牛肉").count() == 0
