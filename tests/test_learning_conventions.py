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


def test_conventions_only_authoritative_pin_first(app):
    with app.app_context():
        food = Category(name="食品", level=1, sort=0)
        util = Category(name="水電", level=1, sort=1)
        low = Category(name="雜項", level=1, sort=2)
        db.session.add_all([food, util, low]); db.session.commit()
        # 牛肉：count4 唯一領先 → 收；瓦斯：釘選 → 收（且優先）；電池：count2 → 不收
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=food.id, count=4))
        db.session.add(KeywordCategoryStat(keyword="瓦斯", category_id=util.id, count=1, pinned=True))
        db.session.add(KeywordCategoryStat(keyword="電池", category_id=low.id, count=2))
        db.session.commit()
        conv = service.learned_conventions()
        kws = [k for k, _ in conv]
        assert "電池" not in kws
        assert conv[0] == ("瓦斯", "水電")     # 釘選優先
        assert ("牛肉", "食品") in conv


def test_conventions_empty(app):
    with app.app_context():
        assert service.learned_conventions() == []


def test_conventions_scope_stats_to_resolved_category(app):
    with app.app_context():
        cat_a = Category(name="分類A", level=1, sort=0)
        cat_b = Category(name="分類B", level=1, sort=1)
        cat_c = Category(name="分類C", level=1, sort=2)
        db.session.add_all([cat_a, cat_b, cat_c]); db.session.commit()
        # 牛肉：A count=10（非釘選）、B count=1（釘選）→ resolve 選 B（釘選優先）
        db.session.add(KeywordCategoryStat(
            keyword="牛肉", category_id=cat_a.id, count=10, pinned=False))
        db.session.add(KeywordCategoryStat(
            keyword="牛肉", category_id=cat_b.id, count=1, pinned=True))
        # 青菜：C count=5（非釘選、唯一領先）
        db.session.add(KeywordCategoryStat(
            keyword="青菜", category_id=cat_c.id, count=5, pinned=False))
        db.session.commit()
        conv = service.learned_conventions()
        assert ("牛肉", "分類B") in conv
        assert ("牛肉", "分類A") not in conv
        assert conv[0][0] == "牛肉"  # 釘選優先於 count


def test_conventions_excludes_inactive_category(app):
    with app.app_context():
        util = Category(name="水電", level=1, sort=0)
        db.session.add(util); db.session.commit()
        db.session.add(KeywordCategoryStat(
            keyword="電費", category_id=util.id, count=4, pinned=False))
        db.session.commit()
        util.active = False
        db.session.commit()
        conv = service.learned_conventions()
        kws = [k for k, _ in conv]
        assert "電費" not in kws
