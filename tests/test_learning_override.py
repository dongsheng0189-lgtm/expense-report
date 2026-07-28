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


def test_override_applies_high_confidence(app):
    with app.app_context():
        a, b, _ = _cats()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=a, count=4))
        db.session.commit()
        assert service.override_category(["牛肉"], b) == a   # 蓋過 gemini 的 b


def test_override_keeps_gemini_when_no_hit(app):
    with app.app_context():
        a, b, _ = _cats()
        assert service.override_category(["不明"], b) == b
        assert service.override_category([], b) == b
        assert service.override_category(None, b) == b


def test_override_pin_wins_over_count(app):
    with app.app_context():
        a, b, c = _cats()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=a, count=9))
        db.session.add(KeywordCategoryStat(keyword="青菜", category_id=b, count=1, pinned=True))
        db.session.commit()
        # 牛肉→a(count9 非釘選)、青菜→b(釘選)；釘選優先
        assert service.override_category(["牛肉", "青菜"], c) == b


def test_override_skips_inactive_category(app):
    with app.app_context():
        a, _, x = _cats()
        cat_x = db.session.get(Category, x)
        cat_x.active = False
        db.session.add(KeywordCategoryStat(keyword="電費", category_id=x, count=5))
        db.session.commit()
        # 電費解出的分類 x 已停用 → B 不應覆蓋，維持 gemini 給的 a
        assert service.override_category(["電費"], a) == a
