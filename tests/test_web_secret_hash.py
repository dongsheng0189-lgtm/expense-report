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


def test_boot_serves_accountant_trigger_hash(app_hash):
    """會計暗號 hash 有下發給已核准裝置。

    2026-08-12：下發位置從 index.html 的 #app-config 改成 GET /api/v1/fx 的 boot 區塊
    （`/` 要能安全進 SW 快取就不能帶 per-device 狀態）。斷言的行為完全沒變，只換位置。
    """
    app = app_hash
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    boot = c.get("/api/v1/fx").get_json()["boot"]
    want = hashlib.sha256("0/64".encode()).hexdigest()
    assert boot["accountant_secret_hash"] == want
