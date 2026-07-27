import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Category
from app.models.keyword_category_stat import KeywordCategoryStat


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
    yield app


def test_persist_and_unique(app):
    with app.app_context():
        c = Category(name="食品", level=1, sort=0)
        db.session.add(c); db.session.commit()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=c.id, count=1))
        db.session.commit()
        row = KeywordCategoryStat.query.one()
        assert row.pinned is False and row.count == 1
        # 同 (keyword, category_id) 再插 → IntegrityError
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=c.id, count=1))
        with pytest.raises(Exception):
            db.session.commit()
        db.session.rollback()
