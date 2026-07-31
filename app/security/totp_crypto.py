from flask import current_app
from cryptography.fernet import Fernet


def totp_enabled():
    return bool(current_app.config.get("TOTP_ENCRYPTION_KEY"))


def _fernet():
    key = current_app.config.get("TOTP_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError("TOTP_ENCRYPTION_KEY 未設定")
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt_secret(base32):
    return _fernet().encrypt(base32.encode()).decode()


def decrypt_secret(cipher):
    return _fernet().decrypt(cipher.encode()).decode()
