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
        meat = Category(name="肉品", level=1, sort=0)   # X：牛肉 resolve 結果（釘選）
        other = Category(name="其他", level=1, sort=1)  # Y：牛肉的雜訊列（非釘選、count 很高）
        veg = Category(name="蔬菜", level=1, sort=2)    # Z：青菜（釘選）
        db.session.add_all([meat, other, veg]); db.session.commit()
        # 牛肉：X 釘選 count=1；Y 非釘選 count=100（雜訊，不應被拿來當 max_count）
        # resolve_category("牛肉") → X（釘選優先於 count）
        db.session.add(KeywordCategoryStat(
            keyword="牛肉", category_id=meat.id, count=1, pinned=True))
        db.session.add(KeywordCategoryStat(
            keyword="牛肉", category_id=other.id, count=100, pinned=False))
        # 青菜：Z 釘選 count=50（唯一列）
        db.session.add(KeywordCategoryStat(
            keyword="青菜", category_id=veg.id, count=50, pinned=True))
        db.session.commit()

        conv = service.learned_conventions()
        kws = [k for k, _ in conv]
        # 兩者都釘選 → 第一層 tier 相同，比 count：牛肉 scoped 後只有 1，青菜 50 → 青菜排前面。
        # 若統計未限定在 resolve 出的分類（bug），牛肉會借到 Y 的 count=100，排到青菜前面，此斷言就會失敗。
        assert kws.index("青菜") < kws.index("牛肉")
        # 牛肉要掛在「解出的（釘選）分類」X 底下，不是雜訊列所在的 Y。
        assert ("牛肉", "肉品") in conv
        assert ("牛肉", "其他") not in conv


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
