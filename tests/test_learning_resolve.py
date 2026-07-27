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


def _cats(n=3):
    cs = [Category(name=f"C{i}", level=1, sort=i) for i in range(n)]
    db.session.add_all(cs); db.session.commit()
    return [c.id for c in cs]


def test_normalize():
    assert service.normalize_keyword("  Beef  ") == "beef"
    assert service.normalize_keyword("牛 肉") == "牛肉"
    assert service.normalize_keyword(None) == ""


def test_resolve_none_when_below_threshold(app):
    with app.app_context():
        a, b, _ = _cats()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=a, count=2))
        db.session.commit()
        assert service.resolve_category("牛肉") is None   # count<3


def test_resolve_unique_lead(app):
    with app.app_context():
        a, b, _ = _cats()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=a, count=4))
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=b, count=1))
        db.session.commit()
        assert service.resolve_category("牛肉") == a


def test_resolve_tie_returns_none(app):
    with app.app_context():
        a, b, _ = _cats()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=a, count=3))
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=b, count=3))
        db.session.commit()
        assert service.resolve_category("牛肉") is None   # 並列

def test_pin_overrides_higher_count(app):
    with app.app_context():
        a, b, _ = _cats()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=a, count=99))
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=b, count=1, pinned=True))
        db.session.commit()
        assert service.resolve_category("牛肉") == b   # 釘選蓋過 count
