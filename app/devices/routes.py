import uuid
from datetime import datetime, timezone, timedelta

from flask import Blueprint, current_app, request, jsonify

from app.extensions import db
from app.models.device import Device

device_bp = Blueprint("device", __name__, url_prefix="/api/v1")

UID_COOKIE_NAME = "device_uid"
UID_COOKIE_MAX_AGE = 60 * 60 * 24 * 365 * 10  # 10 年
PENDING_DEVICE_TTL_MINUTES = 10  # 待核准裝置逾此分鐘仍未核准 → 自動刪除（清出列表）


def _get_cookie_uid():
    return (request.cookies.get(UID_COOKIE_NAME) or "").strip() or None


def _set_uid_cookie(resp, uid):
    resp.set_cookie(
        UID_COOKIE_NAME, uid,
        max_age=UID_COOKIE_MAX_AGE,
        httponly=True,
        secure=current_app.config.get("SESSION_COOKIE_SECURE", False),
        samesite="Lax",
    )


def _clean_str(value, max_len):
    """非字串一律視為缺值；字串去頭尾空白並截斷到欄位長度。"""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return None
    return value[:max_len]


def _cleanup_pending_devices(exclude_uid=None):
    """刪除逾 TTL 仍未核准的待核准裝置。回傳刪除筆數。

    exclude_uid：略過此 client_uid（給 register-device 用——正在註冊的本機不該被自己的
    清理呼叫刪掉又重建，否則其 created_at 會被重置、10 分逾時規則永遠不生效）。
    """
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=PENDING_DEVICE_TTL_MINUTES)
    q = Device.query.filter(Device.is_approved.is_(False), Device.created_at < cutoff)
    if exclude_uid:
        q = q.filter(Device.client_uid != exclude_uid)
    stale = q.all()
    for d in stale:
        db.session.delete(d)
    if stale:
        db.session.commit()
    return len(stale)


def is_device_authorized(client_uid):
    """僅用 client_uid 判斷；fingerprint 永不參與。"""
    if not client_uid:
        return False
    d = Device.query.filter_by(client_uid=client_uid).first()
    if not d or not d.is_approved or d.is_revoked:
        return False
    if d.bound_user_id and d.bound_user and not d.bound_user.active:
        return False
    # 店別停用：該店的（共用）裝置一律視為未授權 → 裝置閘 403 + 計算機拿不到暗號，
    # 該店所有人員/主管直接卡在最外層計算機。但綁定經理(super_admin)的裝置不擋，
    # 以免經理把自己鎖在外面、無法進後台重新啟用該店。
    if d.store_id and d.store and not d.store.active:
        if not (d.bound_user and d.bound_user.role == "super_admin"):
            return False
    return True


@device_bp.post("/register-device")
def register_device():
    data = request.get_json(silent=True) or {}
    fp = _clean_str(data.get("fingerprint"), 512)
    body_uid = _clean_str(data.get("client_uid"), 64)
    device_name = _clean_str(data.get("device_name"), 100) or "Unknown"

    uid = _get_cookie_uid() or body_uid
    uid = uid[:64] if uid else uid

    try:
        # 排除正在註冊的本機：否則本機若已逾 TTL，會被自己的註冊清理刪掉又重建，
        # created_at 被重置成現在 → 10 分逾時規則永遠不生效。真正逾時清理交給 list_devices。
        _cleanup_pending_devices(exclude_uid=uid)
    except Exception:
        db.session.rollback()
        import logging
        logging.getLogger(__name__).warning("register-device cleanup failed", exc_info=True)

    device = Device.query.filter_by(client_uid=uid).first() if uid else None

    if device is None:
        uid = uid or uuid.uuid4().hex
        device = Device(client_uid=uid, fingerprint=fp, device_name=device_name)
        db.session.add(device)
    else:
        device.last_seen_at = datetime.now(timezone.utc)
        if fp:
            device.fingerprint = fp
    db.session.commit()

    resp = jsonify(status="ok",
                   approved=device.is_approved,
                   revoked=device.is_revoked)
    _set_uid_cookie(resp, uid)
    return resp
