import logging
from datetime import datetime, timezone, timedelta

from flask import request, current_app
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.login_lock import LoginLock
from app.models.security_event import SecurityEvent
from app.devices.routes import UID_COOKIE_NAME
from app.security.edge import get_real_client_ip

logger = logging.getLogger(__name__)


def _now():
    return datetime.now(timezone.utc)


def attempt_key():
    uid = (request.cookies.get(UID_COOKIE_NAME) or "").strip() or "-"
    ip = get_real_client_ip() or "unknown"
    return f"{uid}|{ip}"


def check_locked(key):
    """回鎖到期時間（UTC）若仍鎖定，否則 None。"""
    row = LoginLock.query.filter_by(key=key).first()
    if not row or not row.locked_until:
        return None
    lu = row.locked_until
    if lu.tzinfo is None:
        lu = lu.replace(tzinfo=timezone.utc)
    return lu if lu > _now() else None


def _get_or_create_locked(key):
    """取得該 key 的列並上 row lock（Postgres: SELECT ... FOR UPDATE；SQLite: 靜默忽略）。
    不存在則插入；並發插入撞 unique 由 IntegrityError 收斂後重取（並取得 row lock）。"""
    row = LoginLock.query.filter_by(key=key).with_for_update().first()
    if row is not None:
        return row
    row = LoginLock(key=key, fail_count=0, lock_count=0)
    db.session.add(row)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        row = LoginLock.query.filter_by(key=key).with_for_update().first()
    return row


def record_failure(key, detail=""):
    """記一次失敗；若因此達門檻而鎖定，回 True 並寫 SecurityEvent，否則 False。"""
    cfg = current_app.config
    max_fails = cfg.get("LOGIN_MAX_FAILS", 5)
    window = cfg.get("LOGIN_FAIL_WINDOW_SECONDS", 600)
    lock_secs = cfg.get("LOGIN_LOCK_SECONDS", 1800)
    now = _now()

    row = _get_or_create_locked(key)

    # 已在鎖定中（TOCTOU：本次取得 row-lock 前已被並發請求鎖定）→ 不再累加/不重複觸鎖或寫事件。
    lu = row.locked_until
    if lu is not None:
        if lu.tzinfo is None:
            lu = lu.replace(tzinfo=timezone.utc)
        if lu > now:
            return False

    ws = row.window_start
    if ws is not None and ws.tzinfo is None:
        ws = ws.replace(tzinfo=timezone.utc)
    # 窗外或首次 → 開新窗
    if ws is None or (now - ws).total_seconds() > window:
        row.window_start = now
        row.fail_count = 0

    row.fail_count += 1
    row.updated_at = now

    just_locked = False
    if row.fail_count >= max_fails:
        row.lock_count += 1
        backoff = lock_secs * (2 ** (row.lock_count - 1))
        row.locked_until = now + timedelta(seconds=backoff)
        row.window_start = None
        row.fail_count = 0
        just_locked = True
        db.session.add(SecurityEvent(
            event_type="login_lockout",
            detail=f"登入連續失敗達上限，已鎖定 {key}（{int(backoff/60)} 分鐘）。最近：{detail}",
        ))
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.warning("record_failure commit failed key=%s", key, exc_info=True)
        # commit 失敗就當這次累加沒發生：回傳「未鎖定」的安全預設，不誤觸 push 通知。
        return False
    if just_locked:
        try:
            from app.push.webpush import notify_lockout
            notify_lockout(detail)
        except Exception:
            logger.warning("notify_lockout failed", exc_info=True)
    return just_locked


def clear_attempts(key):
    """成功登入 → 清空該 key 的失敗計數與鎖定（保留 lock_count 供退避記憶？此處一併清）。"""
    row = LoginLock.query.filter_by(key=key).first()
    if row:
        db.session.delete(row)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            logger.warning("clear_attempts commit failed key=%s", key, exc_info=True)
