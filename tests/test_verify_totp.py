from datetime import datetime, timezone

import pyotp
import pytest
from cryptography.fernet import Fernet
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import User, Store, Device
from app.security.totp_crypto import encrypt_secret


class _Cfg(TestConfig):
    TOTP_ENCRYPTION_KEY = Fernet.generate_key().decode()


def _app():
    app = create_app(_Cfg)
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        db.session.add(Device(client_uid="dev1", store_id=s.id, is_approved=True))
        secret = pyotp.random_base32()
        acc = User(name="會計A", role="accountant"); acc.set_password("123456")
        acc.totp_secret_enc = encrypt_secret(secret)
        emp = User(name="員工A", role="employee", store_id=s.id); emp.set_password("123456")
        db.session.add_all([acc, emp]); db.session.commit()
        app._secret = secret; app._store = s.id
    return app


def _app_with_inactive_accountant():
    """停用會計：totp_secret_enc/密碼皆正確，但 active=False。"""
    app = create_app(_Cfg)
    with app.app_context():
        db.create_all()
        secret = pyotp.random_base32()
        acc = User(name="停用會計", role="accountant", active=False)
        acc.set_password("123456")
        acc.totp_secret_enc = encrypt_secret(secret)
        db.session.add(acc); db.session.commit()
        app._secret = secret
    return app


def _app_with_deleted_accountant():
    """軟刪除會計：totp_secret_enc/密碼皆正確，但 deleted_at 有值。"""
    app = create_app(_Cfg)
    with app.app_context():
        db.create_all()
        secret = pyotp.random_base32()
        acc = User(name="已刪會計", role="accountant")
        acc.set_password("123456")
        acc.totp_secret_enc = encrypt_secret(secret)
        acc.deleted_at = datetime.now(timezone.utc)
        db.session.add(acc); db.session.commit()
        app._secret = secret
    return app


@pytest.fixture
def app_totp():
    return _app()


def _client(app):
    c = app.test_client(); c.set_cookie("device_uid", "dev1"); return c


def test_verify_totp_ok(app_totp):
    app = app_totp
    code = pyotp.TOTP(app._secret).now()
    r = _client(app).post("/auth/verify-totp", json={"password": "123456", "code": code})
    assert r.status_code == 200 and r.get_json()["role"] == "accountant"


def test_verify_totp_wrong_code_fails(app_totp):
    r = _client(app_totp).post("/auth/verify-totp", json={"password": "123456", "code": "000000"})
    assert r.get_json()["status"] != "ok"


def test_normal_verify_excludes_accountant(app_totp):
    # 會計即使密碼對，一般 verify 也不放行（且不會因為缺臉而放行）
    r = _client(app_totp).post("/auth/verify", json={"password": "123456"})
    assert r.get_json().get("status") != "ok"


def test_verify_totp_rejects_inactive_accountant():
    # 停用會計：密碼/動態碼皆正確，但 active=False → 不得放行
    app = _app_with_inactive_accountant()
    code = pyotp.TOTP(app._secret).now()
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    r = c.post("/auth/verify-totp", json={"password": "123456", "code": code})
    assert r.get_json()["status"] != "ok"


def test_verify_totp_rejects_soft_deleted_accountant():
    # 已軟刪除會計：密碼/動態碼皆正確，但 deleted_at 有值 → 不得放行
    app = _app_with_deleted_accountant()
    code = pyotp.TOTP(app._secret).now()
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    r = c.post("/auth/verify-totp", json={"password": "123456", "code": code})
    assert r.get_json()["status"] != "ok"
