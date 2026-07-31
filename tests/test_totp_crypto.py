import pytest
from app import create_app
from app.config import TestConfig


def _app(key):
    class C(TestConfig):
        TOTP_ENCRYPTION_KEY = key
    return create_app(C)


def test_totp_enabled_reflects_key():
    from cryptography.fernet import Fernet
    from app.security.totp_crypto import totp_enabled
    with _app("").app_context():
        assert totp_enabled() is False
    with _app(Fernet.generate_key().decode()).app_context():
        assert totp_enabled() is True


def test_encrypt_decrypt_roundtrip_and_not_plaintext():
    from cryptography.fernet import Fernet
    from app.security.totp_crypto import encrypt_secret, decrypt_secret
    with _app(Fernet.generate_key().decode()).app_context():
        s = "JBSWY3DPEHPK3PXP"
        c = encrypt_secret(s)
        assert c != s and s not in c          # 不是明碼
        assert decrypt_secret(c) == s          # 可還原


def test_service_secret_uri_qr_verify():
    import pyotp
    from app.security.totp_service import new_secret, provisioning_uri, qr_data_uri, verify_code
    s = new_secret()
    assert len(s) >= 16
    uri = provisioning_uri(s, "會計A")
    assert uri.startswith("otpauth://totp/")
    qr = qr_data_uri(uri)
    assert qr.startswith("data:image/")
    assert verify_code(s, pyotp.TOTP(s).now()) is True
    assert verify_code(s, "000000") in (True, False)   # 不炸即可
