import hashlib
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import User, Device, Store


def _app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        sa = User(name="經理", role="super_admin"); sa.set_password("123456")
        sa.face_encoding = b"x" * 8
        db.session.add_all([sa, Device(client_uid="dev1", store_id=s.id, is_approved=True)])
        db.session.commit()
    return app


@pytest.fixture
def app_hash():
    return _app()


def test_index_serves_accountant_trigger_hash(app_hash):
    app = app_hash
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    html = c.get("/").get_data(as_text=True)
    want = hashlib.sha256("0/64".encode()).hexdigest()
    assert want in html            # 會計暗號 hash 有下發
