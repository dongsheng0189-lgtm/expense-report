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


def _named_cat(name):
    c = Category(name=name, level=2, sort=0)
    db.session.add(c); db.session.commit()
    return c.id


def test_override_skips_hidden_categories(app):
    """舊釘選不能把新單分到員工選單上沒有的分類（隱藏 4 項）——那會讓分類欄出現
    選不到的值，主管一打勾就被靜默清成 null。與 categories()/gemini.py 共用同一組常數。"""
    with app.app_context():
        a = _cats()[0]
        hidden = _named_cat("中廚修繕費")
        db.session.add(KeywordCategoryStat(
            keyword="修水管", category_id=hidden, count=0, pinned=True))
        db.session.commit()
        assert service.override_category(["修水管"], a) == a


def test_override_skips_accountant_only_categories(app):
    """同理，「神秘彩金」「公關費」只有會計選得到，AI/學習都不該把新單丟進去。"""
    with app.app_context():
        a = _cats()[0]
        secret = _named_cat("神秘彩金")
        db.session.add(KeywordCategoryStat(keyword="彩金", category_id=secret, count=7))
        db.session.commit()
        assert service.override_category(["彩金"], a) == a


def test_override_skips_inactive_category(app):
    with app.app_context():
        a, _, x = _cats()
        cat_x = db.session.get(Category, x)
        cat_x.active = False
        db.session.add(KeywordCategoryStat(keyword="電費", category_id=x, count=5))
        db.session.commit()
        # 電費解出的分類 x 已停用 → B 不應覆蓋，維持 gemini 給的 a
        assert service.override_category(["電費"], a) == a
