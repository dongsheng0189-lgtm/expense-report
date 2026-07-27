import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models.user import User
from app.models.push_subscription import PushSubscription


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
    yield app


def test_persist_and_unique_endpoint(app):
    with app.app_context():
        u = User(name="老闆", role="super_admin", store_id=None)
        u.set_password("111111")
        db.session.add(u); db.session.commit()
        db.session.add(PushSubscription(
            user_id=u.id, endpoint="https://push/1", p256dh="k", auth="a"))
        db.session.commit()
        assert PushSubscription.query.count() == 1
        # 同 endpoint 再插 → IntegrityError
        db.session.add(PushSubscription(
            user_id=u.id, endpoint="https://push/1", p256dh="k2", auth="a2"))
        with pytest.raises(Exception):
            db.session.commit()
        db.session.rollback()
