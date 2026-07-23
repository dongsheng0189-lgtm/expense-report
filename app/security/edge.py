import hmac

from flask import request, current_app, jsonify


def _cf_secret():
    return current_app.config.get("CLOUDFLARE_SHARED_SECRET") or ""


def is_from_cloudflare(req=None):
    """僅在請求帶有 Cloudflare Transform Rule 加的共享密鑰 header 且相符時為真。
    未設密鑰（dev/local）一律回 False。"""
    req = req or request
    secret = _cf_secret()
    if not secret:
        return False
    header = current_app.config.get("CLOUDFLARE_ORIGIN_VERIFY_HEADER", "X-Origin-Verify")
    provided = req.headers.get(header) or ""
    return hmac.compare_digest(provided, secret)  # constant-time：避免密鑰比對時序側通道


def get_real_client_ip(req=None):
    """真實 client IP：只有確認經過 Cloudflare 時才採信 CF-Connecting-IP，
    否則用 remote_addr（絕不信任可偽造的 X-Forwarded-For 最左值）。"""
    req = req or request
    if is_from_cloudflare(req):
        cf_ip = (req.headers.get("CF-Connecting-IP") or "").strip()
        if cf_ip:
            return cf_ip
    return req.remote_addr


# Zeabur 健康檢查直連原站、不經 CF，必須豁免。
_CF_ONLY_EXEMPT_PATHS = ("/health",)


def register_edge(app):
    @app.before_request
    def _cloudflare_only():
        # 只在有設共享密鑰（= 部署在 CF 後）時強制；dev/local 未設則放行。
        if not _cf_secret():
            return None
        if (request.path or "") in _CF_ONLY_EXEMPT_PATHS:
            return None
        if not is_from_cloudflare():
            return jsonify(status="forbidden_origin"), 403
        return None

    @app.after_request
    def _security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("X-Frame-Options", "DENY")  # 舊瀏覽器；新版靠 CSP frame-ancestors
        if app.config.get("HSTS_ENABLED"):
            resp.headers.setdefault(
                "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
            )
        # CSP 先 Report-Only：不阻擋，只回報。img-src 先放寬（data/blob 供相機/縮圖）。
        # ⚠️ 改成 enforcing 前，另案確認：R2 縮圖若走跨網域 <img src>，img-src 要加該網域；
        #    否則縮圖會被擋。style 'unsafe-inline' 因現有大量 inline style="" 需保留。
        resp.headers.setdefault(
            "Content-Security-Policy-Report-Only",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'"
        )
        return resp
