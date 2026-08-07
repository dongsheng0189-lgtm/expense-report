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
    uri = provisioning_uri(s)
    assert uri.startswith("otpauth://totp/")
    qr = qr_data_uri(uri)
    assert qr.startswith("data:image/")
    assert verify_code(s, pyotp.TOTP(s).now()) is True
    assert verify_code(s, "000000") in (True, False)   # 不炸即可


def test_provisioning_uri_偽裝成_calculator_且不含個資():
    """整個 App 偽裝成計算機，Authenticator 上不能露出系統名稱或使用者姓名。"""
    from app.security.totp_service import new_secret, provisioning_uri
    uri = provisioning_uri(new_secret())
    assert "issuer=calculator" in uri
    assert "otpauth://totp/calculator" in uri
    assert "雜支系統" not in uri
    assert "%E9%9B%9C" not in uri   # 「雜」的 percent-encoding，防 quote 後仍留在 label 裡
