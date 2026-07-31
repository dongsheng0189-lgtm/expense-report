import base64
import io
import pyotp
import segno


def new_secret():
    return pyotp.random_base32()


def provisioning_uri(secret, account_name):
    return pyotp.totp.TOTP(secret).provisioning_uri(name=account_name, issuer_name="雜支系統")


def qr_data_uri(uri):
    buf = io.BytesIO()
    segno.make(uri, error="m").save(buf, kind="png", scale=5)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"data:image/png;base64,{b64}"


def verify_code(secret, code):
    try:
        return pyotp.TOTP(secret).verify(str(code or ""), valid_window=1)
    except Exception:
        return False
