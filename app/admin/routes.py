import base64
import ipaddress
from datetime import datetime, timezone
from flask import Blueprint, request, jsonify, current_app
from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.user import User, ROLES, is_valid_pin
from app.models.store import Store
from app.models.user_hidden_store import UserHiddenStore, hidden_store_ids
from app.models.device import Device
from app.models.login_lock import LoginLock
from app.models.security_event import SecurityEvent
from app.models.push_subscription import PushSubscription
from app.push import webpush as push
from app.auth.decorators import current_user, role_required
from app.security.edge import get_real_client_ip
from app.face.engine import encode_face_async
from app.expenses.logic import iso_utc

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _manages(actor, target):
    if actor is None:
        return False
    if actor.role == "super_admin":
        return True
    if actor.role == "manager":
        return (
            target.role == "employee"
            and target.store_id is not None
            and target.store_id == actor.store_id
        )
    return False


@admin_bp.post("/stores")
@role_required("super_admin")
def create_store():
    data = request.get_json(silent=True) or {}
    code = (data.get("code") or "").strip()
    # 店別以英文代碼為唯一識別；未給 name 時 name 預設等於 code。
    name = (data.get("name") or "").strip() or code
    if not code:
        return jsonify(status="error", message="code required"), 400
    if Store.query.filter_by(code=code).first() or Store.query.filter_by(name=name).first():
        return jsonify(status="error", message="store exists"), 409
    store = Store(name=name, code=code)
    db.session.add(store); db.session.commit()
    return jsonify(status="ok", id=store.id)


@admin_bp.get("/stores")
@role_required("manager", "super_admin")
def list_stores():
    # 經理與主管皆回全部店：主管改「本店帳號」的店別時需要目標店清單（店代碼非敏感資料）。
    # allowed_ips（地點閘白名單）只回給 super_admin：主管不該知道此功能存在，由經理把關。
    actor = current_user()
    is_super = actor is not None and actor.role == "super_admin"
    stores = Store.query.order_by(Store.id).all()
    hidden = hidden_store_ids(actor)   # 「可視」改成依目前登入者算（每帳號獨立）
    return jsonify(status="ok", stores=[
        {"id": s.id, "name": s.name, "code": s.code,
         "active": s.active, "viewable": s.id not in hidden,
         **({"allowed_ips": s.get_allowed_ips()} if is_super else {})} for s in stores
    ])


@admin_bp.delete("/stores/<int:store_id>")
@role_required("super_admin")
def delete_store(store_id):
    store = db.session.get(Store, store_id)
    if store is None:
        return jsonify(status="error", message="store not found"), 404
    # 有帳號或裝置綁定的店不可刪（避免孤兒資料/破壞在用中的店）
    if User.query.filter_by(store_id=store_id).count() > 0:
        return jsonify(status="error", message="store has users"), 409
    if Device.query.filter_by(store_id=store_id).count() > 0:
        return jsonify(status="error", message="store has devices"), 409
    db.session.delete(store); db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/stores/<int:store_id>/active")
@role_required("super_admin")
def set_store_active(store_id):
    """停用／啟用店別的「對外連結」（僅經理）：停用→該店裝置擋在計算機外（見 is_device_authorized）。
    與 viewable（檢視顯示）是兩回事，互不影響。"""
    data = request.get_json(silent=True) or {}
    active = data.get("active")
    if not isinstance(active, bool):
        return jsonify(status="error", message="active must be bool"), 400
    store = db.session.get(Store, store_id)
    if store is None:
        return jsonify(status="error", message="store not found"), 404
    store.active = active
    db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/stores/<int:store_id>/viewable")
@role_required("super_admin")
def set_store_viewable(store_id):
    """設定店別是否出現在「目前這位經理自己」的檢視裡（選店選單／月報表等）：
    每帳號獨立（見 UserHiddenStore），改自己的不影響其他經理；也不影響該店營運。"""
    data = request.get_json(silent=True) or {}
    viewable = data.get("viewable")
    if not isinstance(viewable, bool):
        return jsonify(status="error", message="viewable must be bool"), 400
    store = db.session.get(Store, store_id)
    if store is None:
        return jsonify(status="error", message="store not found"), 404
    actor = current_user()
    row = UserHiddenStore.query.filter_by(user_id=actor.id, store_id=store_id).first()
    if viewable:
        if row is not None:
            db.session.delete(row)   # 取消隱藏 → 顯示
    else:
        if row is None:
            db.session.add(UserHiddenStore(user_id=actor.id, store_id=store_id))  # 加入隱藏
    db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/users")
@role_required("manager", "super_admin")
def create_user():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    password = str(data.get("password") or "")
    role = data.get("role") or "employee"
    store_id = data.get("store_id")
    if not name or not password or role not in ROLES:
        return jsonify(status="error", message="invalid input"), 400
    if not is_valid_pin(password):
        return jsonify(status="error", message="pin must be 6 digits"), 400

    actor = current_user()
    # normalize store_id to int when present
    if store_id is not None:
        try:
            store_id = int(store_id)
        except (TypeError, ValueError):
            return jsonify(status="error", message="invalid store_id"), 400
        if db.session.get(Store, store_id) is None:
            return jsonify(status="error", message="store not found"), 400
    if actor.role == "manager":
        if role != "employee" or store_id != actor.store_id:
            return jsonify(status="error", message="forbidden"), 403
    # 店別與角色脫鉤：store_id 依傳入（None 允許），不因角色強制。

    # 建帳號必須錄臉（帳號皆需臉登入；REQUIRE_FACE_ON_CREATE prod 預設開）。有臉則當場驗到臉
    # 才連同編碼一起建立（原子）；沒臉且要求開啟則拒絕，不建立無臉帳號。
    face_image = data.get("face_image")
    encoding = None
    if face_image:
        try:
            img_bytes = base64.b64decode(str(face_image).split(",")[-1])
        except Exception:
            img_bytes = b""
        encoding = encode_face_async(img_bytes)
        if encoding is None:
            return jsonify(status="face_not_found", message="未偵測到人臉，請重新錄臉"), 400
    elif role != "accountant" and current_app.config.get("REQUIRE_FACE_ON_CREATE", True):
        return jsonify(status="face_required", message="必須先錄臉才能建立帳號"), 400

    user = User(name=name, role=role, store_id=store_id)
    user.set_password(password)
    if encoding is not None:
        import numpy as np
        user.face_encoding = np.asarray(encoding, dtype=np.float64).tobytes()
    db.session.add(user); db.session.commit()
    return jsonify(status="ok", id=user.id)


@admin_bp.get("/users")
@role_required("manager", "super_admin")
def list_users():
    actor = current_user()
    q = User.query.filter(User.deleted_at.is_(None))
    if actor.role == "super_admin":
        store_id_filter = request.args.get("store_id", type=int)
        if store_id_filter is not None:
            q = q.filter(User.store_id == store_id_filter)
    else:  # manager：僅本店
        q = q.filter(User.store_id == actor.store_id)
    users = q.order_by(User.id).all()
    return jsonify(status="ok", users=[
        {"id": u.id, "name": u.name, "role": u.role, "store_id": u.store_id,
         "active": u.active, "has_face": u.face_encoding is not None}
        for u in users
    ])


@admin_bp.post("/users/<int:user_id>/password")
@role_required("manager", "super_admin")
def reset_password(user_id):
    data = request.get_json(silent=True) or {}
    new_password = str(data.get("password") or "")
    if not new_password:
        return jsonify(status="error", message="password required"), 400
    target = db.session.get(User, user_id)
    if target is None:
        return jsonify(status="error", message="user not found"), 404
    if not _manages(current_user(), target):
        return jsonify(status="error", message="forbidden"), 403
    if not is_valid_pin(new_password):
        return jsonify(status="error", message="pin must be 6 digits"), 400
    target.set_password(new_password); db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/users/<int:user_id>/active")
@role_required("manager", "super_admin")
def set_user_active(user_id):
    data = request.get_json(silent=True) or {}
    active = data.get("active")
    if not isinstance(active, bool):
        return jsonify(status="error", message="active must be bool"), 400
    target = db.session.get(User, user_id)
    if target is None:
        return jsonify(status="error", message="user not found"), 404
    actor = current_user()
    if active is False and target.id == actor.id:
        return jsonify(status="error", message="cannot deactivate self"), 400
    if not _manages(actor, target):
        return jsonify(status="error", message="forbidden"), 403
    if active is False and target.role == "super_admin":
        # Defence-in-depth (spec §5.3 禁止停用最後一位在職 super_admin)。
        # 目前結構上被上方自我守門完全遮蔽而不可達：能走到這裡且 target != actor 的
        # actor 自己必為在職 super_admin（current_user 要求 active=True），故 others>=1；
        # 而 actor == target 早已被自我守門 400 攔下。刻意保留，避免未來若重構自我守門
        # 時「最後一位 super_admin」的保護被悄悄拿掉而無人察覺。
        others = User.query.filter(
            User.role == "super_admin",
            User.active.is_(True),
            User.id != target.id,
        ).count()
        if others == 0:
            return jsonify(status="error", message="cannot deactivate last super_admin"), 400
    target.active = active
    db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/users/<int:user_id>/store")
@role_required("manager", "super_admin")
def set_user_store(user_id):
    """改帳號店別：經理可改任何人；主管僅本店員工（沿用 _manages）。目標店可為任一有效店或 null。"""
    data = request.get_json(silent=True) or {}
    store_id = data.get("store_id")
    target = db.session.get(User, user_id)
    if target is None:
        return jsonify(status="error", message="user not found"), 404
    actor = current_user()
    # 經理可改任何人；主管可改本店員工，也可改自己的店別
    if not (_manages(actor, target) or target.id == actor.id):
        return jsonify(status="error", message="forbidden"), 403
    if store_id is not None:
        try:
            store_id = int(store_id)
        except (TypeError, ValueError):
            return jsonify(status="error", message="invalid store_id"), 400
        if db.session.get(Store, store_id) is None:
            return jsonify(status="error", message="store not found"), 400
    target.store_id = store_id
    db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/users/<int:user_id>/role")
@role_required("super_admin")
def set_user_role(user_id):
    """改帳號角色：僅經理(super_admin)。守門：不可改自己、不可把最後一位在職經理降級。"""
    data = request.get_json(silent=True) or {}
    role = data.get("role")
    if role not in ROLES:
        return jsonify(status="error", message="invalid role"), 400
    target = db.session.get(User, user_id)
    if target is None:
        return jsonify(status="error", message="user not found"), 404
    actor = current_user()
    if target.id == actor.id:
        return jsonify(status="error", message="cannot change own role"), 400
    if target.role == "super_admin" and role != "super_admin":
        others = User.query.filter(
            User.role == "super_admin",
            User.active.is_(True),
            User.id != target.id,
        ).count()
        if others == 0:
            return jsonify(status="error", message="cannot demote last super_admin"), 400
    target.role = role
    db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/me/password")
def change_own_password():
    actor = current_user()
    if actor is None:
        return jsonify(status="error", message="unauthenticated"), 401
    data = request.get_json(silent=True) or {}
    if not actor.check_password(str(data.get("old_password") or "")):
        return jsonify(status="error", message="wrong old password"), 400
    new_password = str(data.get("new_password") or "")
    if not new_password:
        return jsonify(status="error", message="new password required"), 400
    if not is_valid_pin(new_password):
        return jsonify(status="error", message="pin must be 6 digits"), 400
    actor.set_password(new_password); db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/users/<int:uid>/totp/setup")
@role_required("super_admin")
def setup_totp(uid):
    """經理設定/重設會計 Authenticator：產新密鑰、Fernet 加密覆蓋(重設即換新、舊碼失效)，
    明碼 base32 只在這次回應的 provisioning_uri/QR 出現，不落 DB。"""
    from app.security.totp_crypto import totp_enabled, encrypt_secret
    from app.security.totp_service import new_secret, provisioning_uri, qr_data_uri
    if not totp_enabled():
        return jsonify(status="error", message="TOTP 未啟用（伺服器未設金鑰）"), 400
    target = db.session.get(User, uid)
    if target is None:
        return jsonify(status="error", message="user not found"), 404
    if target.role != "accountant":
        return jsonify(status="error", message="僅會計可設定驗證器"), 400
    secret = new_secret()
    try:
        target.totp_secret_enc = encrypt_secret(secret)
    except ValueError:
        db.session.rollback()
        return jsonify(status="error", message="TOTP 金鑰設定錯誤"), 400
    db.session.commit()
    uri = provisioning_uri(secret, target.name)
    return jsonify(status="ok", provisioning_uri=uri, qr=qr_data_uri(uri))


def _pending_device_pred():
    """未認證（待核准）裝置：尚未核准、也未撤銷。
    此類裝置與店別無關（註冊時無 store_id，核准時才指派），任何管理者都可見、
    且不受「選店」過濾——選店只縮限已認證裝置。"""
    return and_(Device.is_approved.is_(False), Device.is_revoked.is_(False))


def _visible_device_query(actor, store_id_filter=None):
    pending = _pending_device_pred()
    if actor.role == "manager":
        return (
            Device.query.outerjoin(User, Device.bound_user_id == User.id)
            .filter(
                or_(
                    Device.store_id == actor.store_id,
                    pending,  # 所有未認證裝置：不受本店限制（比照經理）
                    User.store_id == actor.store_id,
                )
            )
        )
    # super_admin
    q = Device.query
    if store_id_filter is not None:
        q = q.filter(or_(Device.store_id == store_id_filter, pending))  # 待核准恆顯示
    return q


def _manages_device(actor, device):
    if actor.role == "super_admin":
        return True
    if actor.role == "manager":
        return (
            (device.store_id is None and not device.is_approved)
            or device.store_id == actor.store_id
            or (device.bound_user is not None and device.bound_user.store_id == actor.store_id)
        )
    return False


@admin_bp.get("/devices")
@role_required("manager", "super_admin")
def list_devices():
    actor = current_user()
    # 載入列表時順手清掉超過 TTL 仍未核准的待核准裝置（不需背景排程；失敗不影響列表）
    from app.devices.routes import _cleanup_pending_devices
    try:
        _cleanup_pending_devices()
    except Exception:
        db.session.rollback()
    store_id_filter = request.args.get("store_id", type=int)
    devices = _visible_device_query(actor, store_id_filter).order_by(
        Device.created_at.desc()
    ).all()
    return jsonify(status="ok", devices=[
        {"id": d.id, "client_uid": d.client_uid, "device_name": d.device_name,
         "store_id": d.store_id, "bound_user_id": d.bound_user_id,
         "is_approved": d.is_approved, "is_revoked": d.is_revoked,
         "created_at": iso_utc(d.created_at), "last_seen_at": iso_utc(d.last_seen_at)}
        for d in devices
    ])


@admin_bp.post("/devices/<int:device_id>/approve")
@role_required("manager", "super_admin")
def approve_device(device_id):
    actor = current_user()
    device = db.session.get(Device, device_id)
    if device is None:
        return jsonify(status="error", message="device not found"), 404
    if not _manages_device(actor, device):
        return jsonify(status="error", message="forbidden"), 403

    data = request.get_json(silent=True) or {}
    bound_user_id = data.get("bound_user_id")
    new_user = data.get("new_user")

    # Validate new_user: if provided, must be a dict
    if new_user is not None and not isinstance(new_user, dict):
        return jsonify(status="error", message="invalid new_user"), 400

    resolved_store_id = None

    if new_user:
        name = (new_user.get("name") or "").strip()
        password = str(new_user.get("password") or "")
        role = new_user.get("role") or "employee"
        if not name or not password:
            return jsonify(status="error", message="name/password required"), 400
        if role not in ROLES:
            return jsonify(status="error", message="invalid role"), 400
        if actor.role == "manager":
            if role != "employee":
                return jsonify(status="error", message="forbidden"), 403
            resolved_store_id = actor.store_id
        else:  # super_admin：店別自由（不選店/None 允許，有值則驗證）
            raw = new_user.get("store_id")
            if raw is not None and raw != "":
                try:
                    resolved_store_id = int(raw)
                except (TypeError, ValueError):
                    return jsonify(status="error", message="invalid store_id"), 400
                if db.session.get(Store, resolved_store_id) is None:
                    return jsonify(status="error", message="store not found"), 400
        if not is_valid_pin(password):
            return jsonify(status="error", message="pin must be 6 digits"), 400
        # 建帳號必須錄臉（與 create_user 一致；base64/current_app/encode_face_async 該檔已 import）
        face_image = new_user.get("face_image")
        encoding = None
        if face_image:
            try:
                img_bytes = base64.b64decode(str(face_image).split(",")[-1])
            except Exception:
                img_bytes = b""
            encoding = encode_face_async(img_bytes)
            if encoding is None:
                return jsonify(status="face_not_found", message="未偵測到人臉，請重新錄臉"), 400
        elif role != "accountant" and current_app.config.get("REQUIRE_FACE_ON_CREATE", True):
            return jsonify(status="face_required", message="必須先錄臉才能建立帳號"), 400
        u = User(name=name, role=role, store_id=resolved_store_id)
        u.set_password(password)
        if encoding is not None:
            import numpy as np
            u.face_encoding = np.asarray(encoding, dtype=np.float64).tobytes()
        db.session.add(u); db.session.flush()
        bound_user_id = u.id

    elif bound_user_id is not None:
        try:
            bound_user_id = int(bound_user_id)
        except (TypeError, ValueError):
            return jsonify(status="error", message="invalid bound_user_id"), 400
        target = db.session.get(User, bound_user_id)
        if target is None:
            return jsonify(status="error", message="user not found"), 404
        if not _manages(actor, target):
            return jsonify(status="error", message="forbidden"), 403
        resolved_store_id = target.store_id

    else:
        return jsonify(status="error", message="nothing to approve"), 400

    if bound_user_id is not None:
        # 換機：撤該 user 其他已核准裝置（撤舊發新）
        for old in Device.query.filter(
            Device.bound_user_id == bound_user_id,
            Device.id != device.id,
            Device.is_approved.is_(True),
        ).all():
            old.is_revoked = True
        device.bound_user_id = bound_user_id

    device.store_id = resolved_store_id
    device.is_approved = True
    device.is_revoked = False
    db.session.commit()
    return jsonify(status="ok", bound_user_id=device.bound_user_id)


@admin_bp.post("/devices/<int:device_id>/revoke")
@role_required("manager", "super_admin")
def revoke_device(device_id):
    actor = current_user()
    device = db.session.get(Device, device_id)
    if device is None:
        return jsonify(status="error", message="device not found"), 404
    if not _manages_device(actor, device):
        return jsonify(status="error", message="forbidden"), 403
    device.is_revoked = True
    db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/devices/<int:device_id>/delete")
@role_required("manager", "super_admin")
def delete_device(device_id):
    """永久刪除單一裝置列（不論狀態：待核准/已核准/已撤銷皆可）。
    刪除後該實體手機下次開 app 會自動重新註冊、需重新核准。可見範圍同 revoke。"""
    actor = current_user()
    device = db.session.get(Device, device_id)
    if device is None:
        return jsonify(status="error", message="device not found"), 404
    if not _manages_device(actor, device):
        return jsonify(status="error", message="forbidden"), 403
    db.session.delete(device)
    db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/devices/pending/clear")
@role_required("manager", "super_admin")
def clear_pending_devices():
    """一鍵清除所有可見的待核准（未認證）裝置：直接刪 row（裝置下次開 app 會自動重新註冊）。
    沿用 _visible_device_query 的可見範圍；未認證裝置與店別無關，故經理/主管皆清全部待核准。"""
    actor = current_user()
    devices = _visible_device_query(actor).filter(_pending_device_pred()).all()
    count = len(devices)
    for d in devices:
        db.session.delete(d)
    db.session.commit()
    return jsonify(status="ok", cleared=count)


def _aware(dt):
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


@admin_bp.get("/security/overview")
@role_required("super_admin")
def security_overview():
    # 2026-07-31：永久鎖——locked_until 只是「鎖定於此時」的標記，不再是到期時間，
    # 只要非 None 即代表鎖定中，不再和 now 比較（否則觸鎖沒多久就會被此頁過濾掉、經理看不到）。
    rows = LoginLock.query.filter(LoginLock.locked_until.isnot(None)).all()
    parsed = []
    uids = set()
    for r in rows:
        lu = _aware(r.locked_until)
        if lu is None:
            continue
        uid, _, ip = (r.key or "").partition("|")
        parsed.append((r, lu, uid, ip))
        if uid and uid != "-":
            uids.add(uid)
    devices_by_uid = (
        {d.client_uid: d for d in Device.query.filter(Device.client_uid.in_(uids)).all()}
        if uids else {}
    )
    active = []
    for r, lu, uid, ip in parsed:
        dev = devices_by_uid.get(uid)
        active.append({
            "id": r.id, "device_uid": uid, "ip": ip,
            "locked_until": lu.isoformat(),
            "fail_count": r.fail_count, "device_id": dev.id if dev else None,
        })
    active.sort(key=lambda x: x["locked_until"], reverse=True)

    evs = (SecurityEvent.query
           .order_by(SecurityEvent.created_at.desc()).limit(10).all())
    events = [{
        "id": e.id, "event_type": e.event_type, "detail": e.detail,
        "created_at": _aware(e.created_at).isoformat() if e.created_at else None,
        "acknowledged": e.acknowledged_at is not None,
    } for e in evs]
    unack = SecurityEvent.query.filter(SecurityEvent.acknowledged_at.is_(None)).count()
    # 版本號只走這支已認證的 super_admin API（啟動時已算好存 config）
    return jsonify(status="ok", active_locks=active, events=events, unack_count=unack,
                   version=current_app.config.get("APP_VERSION", "----"))


@admin_bp.post("/security/ack")
@role_required("super_admin")
def security_ack():
    now = datetime.now(timezone.utc)
    me = current_user()
    SecurityEvent.query.filter(SecurityEvent.acknowledged_at.is_(None)).update(
        {SecurityEvent.acknowledged_at: now, SecurityEvent.acknowledged_by: me.id},
        synchronize_session=False,
    )
    db.session.commit()
    return jsonify(status="ok", unack_count=0)


@admin_bp.get("/push/public-key")
@role_required("super_admin")
def push_public_key():
    if not push.push_enabled():
        return jsonify(status="disabled")
    return jsonify(status="ok", key=current_app.config["VAPID_PUBLIC_KEY"])


@admin_bp.post("/push/subscribe")
@role_required("super_admin")
def push_subscribe():
    if not push.push_enabled():
        return jsonify(status="disabled"), 503
    body = request.get_json(silent=True) or {}
    endpoint = body.get("endpoint")
    keys = body.get("keys") or {}
    p256dh = keys.get("p256dh")
    auth = keys.get("auth")
    if not endpoint or not p256dh or not auth:
        return jsonify(status="error", message="缺少必要欄位"), 400
    me = current_user()
    row = PushSubscription.query.filter_by(endpoint=endpoint).first()
    if row is None:
        row = PushSubscription(endpoint=endpoint)
        db.session.add(row)
    row.user_id = me.id
    row.p256dh = p256dh
    row.auth = auth
    try:
        db.session.commit()
    except IntegrityError:
        # select-then-insert 非原子：並發同 endpoint 撞 unique → rollback 後改 update 既有列。
        db.session.rollback()
        row = PushSubscription.query.filter_by(endpoint=endpoint).first()
        if row is not None:
            row.user_id = me.id
            row.p256dh = p256dh
            row.auth = auth
            db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/push/unsubscribe")
@role_required("super_admin")
def push_unsubscribe():
    body = request.get_json(silent=True) or {}
    endpoint = body.get("endpoint")
    me = current_user()
    if endpoint:
        PushSubscription.query.filter_by(endpoint=endpoint, user_id=me.id).delete()
        db.session.commit()
    return jsonify(status="ok")


def _revoke_device_row(device):
    """撤銷裝置（與 revoke_device 端點同效果：擋掉 is_device_authorized）。"""
    device.is_revoked = True


@admin_bp.post("/security/locks/<int:lock_id>/unlock")
@role_required("super_admin")
def security_unlock(lock_id):
    row = db.session.get(LoginLock, lock_id)
    if row is None:
        return jsonify(status="error", message="lock not found"), 404
    db.session.delete(row)
    db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/security/locks/<int:lock_id>/block-device")
@role_required("super_admin")
def security_block_device(lock_id):
    row = db.session.get(LoginLock, lock_id)
    if row is None:
        return jsonify(status="error", message="lock not found"), 404
    uid, _, _ip = (row.key or "").partition("|")
    if not uid or uid == "-":
        return jsonify(status="error", message="此鎖定無對應裝置（可能為 seed 期或無裝置 cookie）"), 400
    dev = Device.query.filter_by(client_uid=uid).first()
    if dev is None:
        return jsonify(status="error", message="此鎖定無對應裝置（查無此裝置）"), 400
    _revoke_device_row(dev)
    db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/security/events/<int:event_id>/delete")
@role_required("super_admin")
def security_delete_event(event_id):
    """刪除單筆資安事件；並記一筆「已讀」的軌跡事件（誰/何時/刪了什麼）。
    操作記錄頁綁單據+分店、放不下全域資安動作，故軌跡記在資安事件流本身。"""
    ev = db.session.get(SecurityEvent, event_id)
    if ev is None:
        return jsonify(status="error", message="event not found"), 404
    actor = current_user()
    now = datetime.now(timezone.utc)
    snippet = (ev.detail or ev.event_type or "")[:80]
    db.session.delete(ev)
    db.session.add(SecurityEvent(
        event_type="event_deleted",
        detail=f"{actor.name} 刪除資安事件 #{event_id}：{snippet}",
        created_at=now, acknowledged_at=now, acknowledged_by=actor.id,  # 記為已讀，不增未讀數
    ))
    db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/users/<int:user_id>/delete")
@role_required("manager", "super_admin")
def delete_user(user_id):
    target = db.session.get(User, user_id)
    if target is None:
        return jsonify(status="error", message="user not found"), 404
    actor = current_user()
    if target.id == actor.id:
        return jsonify(status="error", message="cannot delete self"), 400
    if not _manages(actor, target):
        return jsonify(status="error", message="forbidden"), 403
    if target.role == "super_admin":
        # Defence-in-depth（同 set_user_active）：目前結構上被上方自我守門完全遮蔽而不可達：
        # 能走到這裡且 target != actor 的 actor 自己必為在職 super_admin（current_user 要求
        # active=True），故 others>=1；而 actor == target 早已被自我守門 400 攔下。刻意保留，
        # 避免未來若重構自我守門時「最後一位 super_admin」的保護被悄悄拿掉而無人察覺。
        others = User.query.filter(
            User.role == "super_admin", User.active.is_(True), User.id != target.id,
        ).count()
        if others == 0:
            return jsonify(status="error", message="cannot delete last super_admin"), 400
    if target.deleted_at is None:
        target.deleted_at = datetime.now(timezone.utc)
        target.active = False
        db.session.commit()
    return jsonify(status="ok")


def _valid_ip_or_cidr(s):
    try:
        if "/" in s:
            ipaddress.ip_network(s, strict=False)
        else:
            ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


@admin_bp.post("/stores/<int:store_id>/allowed-ips")
@role_required("super_admin")
def set_store_allowed_ips(store_id):
    store = db.session.get(Store, store_id)
    if store is None:
        return jsonify(status="error", message="store not found"), 404
    data = request.get_json(silent=True) or {}
    ips = data.get("ips")
    if not isinstance(ips, list):
        return jsonify(status="error", message="ips must be a list"), 400
    cleaned = []
    for item in ips:
        item = str(item).strip()
        if not item:
            continue
        if not _valid_ip_or_cidr(item):
            return jsonify(status="error", message=f"invalid ip/cidr: {item}"), 400
        if item not in cleaned:
            cleaned.append(item)
    store.set_allowed_ips(cleaned)
    db.session.commit()
    return jsonify(status="ok", allowed_ips=store.get_allowed_ips())


@admin_bp.post("/stores/<int:store_id>/allowed-ips/add-current")
@role_required("super_admin")
def add_current_store_ip(store_id):
    store = db.session.get(Store, store_id)
    if store is None:
        return jsonify(status="error", message="store not found"), 404
    ip = (get_real_client_ip() or "").strip()
    if not _valid_ip_or_cidr(ip):
        return jsonify(status="error", message="無法取得目前有效 IP"), 400
    cur = store.get_allowed_ips()
    if ip not in cur:
        cur.append(ip)
        store.set_allowed_ips(cur)
        db.session.commit()
    return jsonify(status="ok", allowed_ips=store.get_allowed_ips(), added=ip)
