from app.extensions import db
from app.models.category import Category
from app.seeds.seed_categories import seed_categories


def test_seed_categories_populates_and_idempotent(app):
    with app.app_context():
        db.create_all()
        assert Category.query.count() == 0
        seed_categories()
        n = Category.query.count()
        assert n > 0
        assert Category.query.filter_by(name="薪資費用", level=1).first() is not None
        assert Category.query.filter_by(name="食材", level=2).first() is not None
        seed_categories()  # idempotent：再跑一次數量不變
        assert Category.query.count() == n


def test_flask_seed_cli_command_seeds_categories(app):
    with app.app_context():
        db.create_all()
    result = app.test_cli_runner().invoke(args=["seed"])
    assert result.exit_code == 0
    with app.app_context():
        assert Category.query.filter_by(level=1).count() > 0
        assert Category.query.filter_by(level=2).count() > 0
