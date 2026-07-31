import time
import pyotp
import pytest
from cryptography.fernet import Fernet
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import User, Store, Device
from app.security.totp_crypto import decrypt_secret


class _Cfg(TestConfig):
    TOTP_ENCRYPTION_KEY = Fernet.generate_key().decode()


def _setup_app():
    app = create_app(_Cfg)
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        sa = User(name="經理", role="super_admin"); sa.set_password("123456")
        acc = User(name="會計A", role="accountant"); acc.set_password("123456")
        emp = User(name="員工A", role="employee", store_id=s.id); emp.set_password("123456")
        db.session.add_all([sa, acc, emp, Device(client_uid="dev1", store_id=s.id, is_approved=True)])
        db.session.commit()
        app._sa, app._acc, app._emp = sa.id, acc.id, emp.id
    return app


@pytest.fixture
def app_setup():
    return _setup_app()


def _sa_client(app):
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    with c.session_transaction() as sess:
        sess["user_id"] = app._sa; sess["_last_request_at"] = int(time.time())
    return c


def test_setup_accountant_stores_ciphertext_and_returns_qr(app_setup):
    app = app_setup
    r = _sa_client(app).post(f"/admin/users/{app._acc}/totp/setup")
    body = r.get_json()
    assert r.status_code == 200 and body["status"] == "ok"
    assert body["provisioning_uri"].startswith("otpauth://totp/")
    assert body["qr"].startswith("data:image/")
    with app.app_context():
        enc = db.session.get(User, app._acc).totp_secret_enc
        assert enc and "otpauth" not in enc          # 是密文
        secret = decrypt_secret(enc)
        assert pyotp.TOTP(secret).verify(pyotp.TOTP(secret).now())


def test_setup_reset_changes_secret(app_setup):
    app = app_setup
    c = _sa_client(app)
    c.post(f"/admin/users/{app._acc}/totp/setup")
    with app.app_context():
        first = db.session.get(User, app._acc).totp_secret_enc
    c.post(f"/admin/users/{app._acc}/totp/setup")
    with app.app_context():
        assert db.session.get(User, app._acc).totp_secret_enc != first


def test_setup_non_accountant_400(app_setup):
    r = _sa_client(app_setup).post(f"/admin/users/{app_setup._emp}/totp/setup")
    assert r.status_code == 400


class _BadKeyCfg(TestConfig):
    # 有值但不是合法 Fernet 金鑰（不是 32 bytes url-safe base64）
    TOTP_ENCRYPTION_KEY = "not-a-valid-fernet-key"


def test_setup_invalid_encryption_key_returns_400_not_500():
    app = create_app(_BadKeyCfg)
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        sa = User(name="經理", role="super_admin"); sa.set_password("123456")
        acc = User(name="會計A", role="accountant"); acc.set_password("123456")
        db.session.add_all([sa, acc, Device(client_uid="dev1", store_id=s.id, is_approved=True)])
        db.session.commit()
        app._sa, app._acc = sa.id, acc.id
    r = _sa_client(app).post(f"/admin/users/{app._acc}/totp/setup")
    assert r.status_code == 400
    assert r.get_json()["status"] == "error"
