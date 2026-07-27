import json
import logging
from concurrent.futures import ThreadPoolExecutor
from flask import current_app
from pywebpush import webpush, WebPushException
from app.extensions import db
from app.models.push_subscription import PushSubscription
from app.models.user import User

logger = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=2)


def push_enabled():
    cfg = current_app.config
    return bool(cfg.get("VAPID_PUBLIC_KEY") and cfg.get("VAPID_PRIVATE_KEY")
                and cfg.get("VAPID_SUBJECT"))


def deliver_lockout(title, body, url):
    """同步送出（假設已在 app context 內）。送給所有 super_admin 訂閱；404/410 刪列。
    正式由 send_to_super_admins 在背景 app_context 呼叫；測試直接呼叫。"""
    cfg = current_app.config
    private_key = cfg.get("VAPID_PRIVATE_KEY")
    subject = cfg.get("VAPID_SUBJECT")
    timeout = cfg.get("WEBPUSH_TIMEOUT", 10)
    payload = json.dumps({"title": title, "body": body, "url": url})
    subs = (PushSubscription.query
            .join(User, User.id == PushSubscription.user_id)
            .filter(User.role == "super_admin").all())
    dead = []
    for s in subs:
        try:
            webpush(
                subscription_info={"endpoint": s.endpoint,
                                   "keys": {"p256dh": s.p256dh, "auth": s.auth}},
                data=payload,
                vapid_private_key=private_key,
                vapid_claims={"sub": subject},
                timeout=timeout,
            )
        except WebPushException as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            if code in (404, 410):
                dead.append(s.id)
            else:
                logger.warning("webpush failed (%s): %s", code, e)
        except Exception as e:  # 網路等其他錯誤：略過不中斷
            logger.warning("webpush error: %s", e)
    if dead:
        PushSubscription.query.filter(PushSubscription.id.in_(dead)).delete(
            synchronize_session=False)
        db.session.commit()


def send_to_super_admins(title, body, url):
    """fire-and-forget：背景執行緒開新 app_context 呼叫 deliver_lockout，不擋呼叫端。"""
    app = current_app._get_current_object()

    def _run():
        try:
            with app.app_context():
                deliver_lockout(title, body, url)
        except Exception as e:
            logger.warning("send_to_super_admins failed: %s", e)

    _executor.submit(_run)


def notify_lockout(detail):
    """鎖定觸發推播。未 enabled 則 no-op。detail 目前不外顯（避免揭露多餘細節）。"""
    if not push_enabled():
        return
    send_to_super_admins(
        title="資安警示：登入鎖定",
        body="偵測到連續登入失敗，已鎖定裝置。點開查看資安事件。",
        url="/",
    )
