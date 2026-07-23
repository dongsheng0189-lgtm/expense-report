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
    return req.headers.get(header) == secret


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
        from flask import request as _rq
        if (_rq.path or "") in _CF_ONLY_EXEMPT_PATHS:
            return None
        if not is_from_cloudflare():
            return jsonify(status="forbidden_origin"), 403
        return None
