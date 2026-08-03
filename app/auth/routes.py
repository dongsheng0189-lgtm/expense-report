import base64
import binascii
import time
import uuid

import numpy as np
from flask import Blueprint, current_app, request, session, jsonify

from app.extensions import db, limiter
from app.models.user import User, is_valid_pin
from app.models.device import Device
from app.devices.routes import UID_COOKIE_NAME, _set_uid_cookie, _clean_str
from app.face.engine import best_match_among, encode_face_async
from app.security.lockout import attempt_key, check_locked, record_failure, clear_attempts
from app.security.edge import get_real_client_ip
from app.security.location import location_ok_for

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


def login(user):
    session["user_id"] = user.id
    session.permanent = True
    session["_last_request_at"] = int(time.time())


@auth_bp.get("/session")
def session_check():
    """客端閒置黑幕保護用的輕量 session 檢查（idle_screen.js 點黑幕時打）。
    本端點非豁免路徑 → 會先經過 _idle_gate：若閒置逾時，閘會先清 session 回
    session_expired 401；未逾時則閘會續期(_last_request_at)。這裡只需回登入與否。"""
    if not session.get("user_id"):
        return jsonify(status="not_logged_in"), 401
    return jsonify(status="ok")


def _super_admin_with_face_count():
    return User.query.filter(
        User.role == "super_admin", User.face_encoding.isnot(None)
    ).count()


@auth_bp.post("/bootstrap")
@limiter.limit(
    "5 per minute",
    exempt_when=lambda: current_app.config.get("TESTING"),
)
def bootstrap():
    """Seed-only 首次啟用：建立第一位 super_admin + 核准當前裝置。"""
    if _super_admin_with_face_count() > 0:
        return jsonify(status="already_initialized"), 403

    data = request.get_json(silent=True) or {}
    name = _clean_str(data.get("name"), 100)
    password = data.get("password")
    password = password if isinstance(password, str) else ""
    face_image = data.get("face_image")

    if not name or not password:
        return jsonify(status="error", message="name/password required"), 400
    if not is_valid_pin(password):
        return jsonify(status="error", message="pin must be 6 digits"), 400
    if not face_image:
        return jsonify(status="face_not_found")

    try:
        img_bytes = base64.b64decode(str(face_image).split(",")[-1])
    except (binascii.Error, ValueError):
        img_bytes = b""
    encoding = encode_face_async(img_bytes)
    if encoding is None:
        return jsonify(status="face_not_found")

    owner = User(name=name, role="super_admin", store_id=None)
    owner.set_password(password)
    owner.face_encoding = np.asarray(encoding, dtype=np.float64).tobytes()
    db.session.add(owner)
    db.session.flush()

    # 競態收斂：flush 後重查，若已有其他 super_admin 搶先建立（race），回滾放棄。
    if _super_admin_with_face_count() > 1:
        db.session.rollback()
        return jsonify(status="already_initialized"), 403

    uid = (request.cookies.get(UID_COOKIE_NAME) or "").strip() or None
    device = Device.query.filter_by(client_uid=uid).first() if uid else None
    if device is None:
        uid = uid or uuid.uuid4().hex
        device = Device(client_uid=uid)
        db.session.add(device)
    device.is_approved = True
    device.is_revoked = False
    device.bound_user_id = owner.id
    db.session.commit()

    login(owner)
    resp = jsonify(status="ok", id=owner.id)
    _set_uid_cookie(resp, uid)
    return resp


def _candidate_users():
    """公務機模式：裝置一經核准（由 device gate 保證），任一在職帳號皆為登入候選，
    不再受裝置所屬店別限制。登入以密碼先過濾、再用人臉在密碼吻合者中找最接近的帳號；
    帳號之間以密碼區分（同密碼且同臉才會判為撞臉 ambiguous）。
    會計排除在外：會計改走 TOTP（見 /auth/verify-totp），一般 PIN+臉這路對會計不生效。"""
    return User.query.filter(
        User.active.is_(True), User.deleted_at.is_(None), User.role != "accountant"
    ).all()


@auth_bp.post("/verify")
@limiter.limit(
    "20 per minute",
    exempt_when=lambda: current_app.config.get("TESTING"),
)
def verify():
    key = attempt_key()
    if check_locked(key) is not None:
        return jsonify(status="too_many_attempts", message="嘗試過多，暫時無法使用"), 429

    data = request.get_json(silent=True) or {}
    password = str(data.get("password") or "")
    face_image = data.get("face_image")

    def _fail(payload):
        record_failure(key, payload.get("status", ""))
        return jsonify(**payload)

    pin_users = [u for u in _candidate_users() if u.check_password(password)]
    if not pin_users:
        return _fail({"status": "wrong_password"})

    face_enrolled = [u for u in pin_users if u.face_encoding is not None]
    if not face_enrolled:
        # 密碼已正確、只是尚未建臉 → 非認證失敗，不計入鎖定（避免誤鎖合法使用者）。
        return jsonify(status="need_face_enroll")
    if not face_image:
        return _fail({"status": "face_mismatch"})

    try:
        img_bytes = base64.b64decode(str(face_image).split(",")[-1])
    except (binascii.Error, ValueError):
        img_bytes = b""
    submitted = encode_face_async(img_bytes)
    if submitted is None:
        return _fail({"status": "face_not_found"})

    matched, info = best_match_among(face_enrolled, submitted)
    if matched is None:
        return _fail({"status": "ambiguous" if info.get("ambiguous") else "face_mismatch"})

    if matched.store_id and matched.store and not matched.store.active:
        # 密碼+人臉皆正確、只是店已停用 → 非認證失敗，不計入鎖定。
        return jsonify(status="store_disabled")

    if current_app.config.get("LOCATION_GATE_ENABLED") and matched.role in ("employee", "manager"):
        if not location_ok_for(matched, get_real_client_ip()):
            # 非本店 IP：非認證失敗，不計鎖定；純 return 不發 session。
            return jsonify(status="location_blocked", message="目前無法使用"), 403

    clear_attempts(key)
    login(matched)
    return jsonify(
        status="ok",
        id=matched.id,
        name=matched.name,
        role=matched.role,
        store_id=matched.store_id,
    )


@auth_bp.post("/verify-totp")
@limiter.limit(
    "20 per minute",
    exempt_when=lambda: current_app.config.get("TESTING"),
)
def verify_totp():
    """會計專屬登入：PIN + Authenticator 動態碼（無臉）。密鑰全程加密，僅在記憶體解密驗碼。"""
    from app.security.totp_crypto import totp_enabled, decrypt_secret
    from app.security.totp_service import verify_code

    key = attempt_key()
    if check_locked(key) is not None:
        return jsonify(status="too_many_attempts", message="嘗試過多，暫時無法使用"), 429
    data = request.get_json(silent=True) or {}
    password = str(data.get("password") or "")
    code = str(data.get("code") or "")

    def _fail(status):
        record_failure(key, status)
        return jsonify(status=status)

    if not totp_enabled():
        return _fail("wrong_password")            # 中性：視同無可驗
    cands = [u for u in User.query.filter(
                User.role == "accountant",
                User.active.is_(True),
                User.deleted_at.is_(None)).all()
             if u.totp_secret_enc and u.check_password(password)]
    if not cands:
        return _fail("wrong_password")
    matched = None
    for u in cands:
        try:
            if verify_code(decrypt_secret(u.totp_secret_enc), code):
                matched = u
                break
        except Exception:
            continue
    if matched is None:
        return _fail("code_mismatch")
    clear_attempts(key)
    login(matched)
    return jsonify(status="ok", id=matched.id, name=matched.name,
                   role=matched.role, store_id=matched.store_id)


@auth_bp.post("/reverify")
@limiter.limit(
    "20 per minute",
    exempt_when=lambda: current_app.config.get("TESTING"),
)
def reverify():
    """短閒置鎖解鎖：只收 PIN，驗證 session 內同一使用者；不清/不發 session。"""
    uid = session.get("user_id")
    if not uid:
        return jsonify(status="not_logged_in"), 401
    user = User.query.filter_by(id=uid, active=True).filter(User.deleted_at.is_(None)).first()
    if user is None:
        session.clear()
        return jsonify(status="not_logged_in"), 401
    key = attempt_key()
    if check_locked(key) is not None:
        return jsonify(status="too_many_attempts", message="嘗試過多，暫時無法使用"), 429
    data = request.get_json(silent=True) or {}
    password = str(data.get("password") or "")
    if not user.check_password(password):
        record_failure(key, "reauth_wrong_password")
        return jsonify(status="wrong_password")
    clear_attempts(key)
    session["_last_request_at"] = int(time.time())  # 解鎖續期
    return jsonify(status="ok")


@auth_bp.post("/logout")
def logout():
    session.clear()
    return jsonify(status="ok")
