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
