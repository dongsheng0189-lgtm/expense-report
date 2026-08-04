import time
from urllib.parse import urlsplit

from flask import request, session, jsonify, current_app, g, has_request_context

from app.models.user import User
from app.models.device import Device
from app.devices.routes import is_device_authorized, UID_COOKIE_NAME
from app.auth.decorators import current_user
from app.security.edge import get_real_client_ip
from app.security.location import location_ok_for

_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def _trusted_origin_hosts():
    raw = current_app.config.get("CSRF_TRUSTED_ORIGINS", "") or ""
    return {h.strip() for h in raw.split(",") if h.strip()}


_EXEMPT_PREFIXES = ("/static/", "/api/v1/")
_EXEMPT_PATHS = ("/health", "/sw.js", "/auth/logout", "/")


def is_seed_mode():
    """任一成立即 seed mode：無 super_admin / 無已核准裝置 / 所有 super_admin 無臉。
    同一請求內 device gate、location gate 各查一次，用 flask.g 快取避免重複查詢；
    快取綁請求生命週期（無 request context 時，如單元測試直接呼叫，每次都即時重查）。"""
    if has_request_context() and "_seed_mode" in g:
        return g._seed_mode

    admins = User.query.filter_by(role="super_admin").all()
    if not admins:
        result = True
    elif Device.query.filter_by(is_approved=True, is_revoked=False).count() == 0:
        result = True
    elif all(a.face_encoding is None for a in admins):
        result = True
    else:
        result = False

    if has_request_context():
        g._seed_mode = result
    return result


def _is_exempt(path):
    return path in _EXEMPT_PATHS or path.startswith(_EXEMPT_PREFIXES)


def register_gates(app):
    @app.before_request
    def _csrf_gate():
        # CSRF：對 unsafe 方法比對 Origin。最外層、最便宜的檢查，偽造請求先擋。
        if request.method in _SAFE_METHODS:
            return None
        origin = request.headers.get("Origin")
        if not origin:
            return None  # 無 Origin：交給 SameSite=Lax 兜底（測試/非瀏覽器/健康檢查）
        origin_host = urlsplit(origin).netloc
        if origin_host in ({request.host} | _trusted_origin_hosts()):
            return None
        return jsonify(status="csrf_failed"), 403

    @app.before_request
    def _device_gate():
        path = request.path or ""
        if _is_exempt(path):
            return None
        if is_seed_mode():
            return None  # 首次啟用：放行以完成 bootstrap
        uid = (request.cookies.get(UID_COOKIE_NAME) or "").strip() or None
        if not is_device_authorized(uid):
            return jsonify(status="device_not_approved"), 403
        return None

    @app.before_request
    def _idle_gate():
        path = request.path or ""
        if _is_exempt(path):
            return None
        if not session.get("user_id"):
            return None
        user = current_user()
        if user is None:
            # 帳號已被停用/刪除(或不存在)→ 清 session、踢回計算機。
            # current_user() 已濾 active=True 且 deleted_at IS NULL；前端 session_guard 接 session_expired 導回 /。
            session.clear()
            return jsonify(status="session_expired"), 401
        now = int(time.time())
        last = session.get("_last_request_at")
        idle_max = current_app.config.get("IDLE_MAX_SECONDS", 15 * 60)
        if user.role == "accountant":
            idle_max = current_app.config.get("ACCOUNTANT_IDLE_MAX_SECONDS", 1800)
        if last is not None and now - last > idle_max:
            session.clear()
            return jsonify(status="session_expired"), 401
        if path == "/auth/reverify":
            return None  # 解鎖端點：不在此滑動/不鎖，交給 view（成功才刷新）
        # 重驗鎖（閒置後重輸 PIN）預設關閉：只有 REAUTH_LOCK_ENABLED 才觸發，否則直接滑動續期。
        lock_secs = current_app.config.get("REAUTH_LOCK_SECONDS", 300)
        if current_app.config.get("REAUTH_LOCK_ENABLED") and last is not None and now - last > lock_secs:
            return jsonify(status="reauth_required"), 401  # 鎖定：不清 session、不滑動
        session["_last_request_at"] = now  # 滑動續期
        return None

    @app.before_request
    def _location_gate():
        if not current_app.config.get("LOCATION_GATE_ENABLED"):
            return None
        path = request.path or ""
        if _is_exempt(path):
            return None
        if is_seed_mode():
            return None
        user = current_user()
        if user is None:
            return None
        if user.role in ("accountant", "super_admin"):
            return None
        if not location_ok_for(user, get_real_client_ip()):
            return jsonify(status="location_blocked", message="目前無法使用"), 403
        return None
