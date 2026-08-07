import base64
import io
import pyotp
import segno


def new_secret():
    return pyotp.random_base32()


def provisioning_uri(secret):
    """產 Authenticator 用的 provisioning URI。

    整個 App 對外偽裝成計算機，所以 Authenticator 上顯示的名稱也必須是 calculator，
    且不帶使用者姓名——會計手機一打開 Authenticator 就不該露出這是什麼系統、誰在用。

    pyotp 2.10.0 的 build_uri 組法是 label = quote(issuer) + ":" + quote(name)，
    所以這裡產出 otpauth://totp/calculator:calculator?secret=...&issuer=calculator。
    刻意不傳 name="" —— 各家 Authenticator 對空 label 的處理不一致（有的顯示空白、
    有的 fallback 成 issuer），傳固定字串才是確定行為。
    """
    return pyotp.totp.TOTP(secret).provisioning_uri(name="calculator", issuer_name="calculator")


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
