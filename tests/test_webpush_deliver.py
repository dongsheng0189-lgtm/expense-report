import pytest
from unittest.mock import patch
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models.user import User
from app.models.push_subscription import PushSubscription
from app.push import webpush as wp


@pytest.fixture
def app():
    app = create_app(TestConfig)
    app.config["VAPID_PUBLIC_KEY"] = "pub"
    app.config["VAPID_PRIVATE_KEY"] = "priv"
    app.config["VAPID_SUBJECT"] = "mailto:a@b.c"
    with app.app_context():
        db.create_all()
    yield app


def _seed(app):
    with app.app_context():
        sa = User(name="老闆", role="super_admin", store_id=None); sa.set_password("111111")
        mgr = User(name="店長", role="manager", store_id=None); mgr.set_password("222222")
        db.session.add_all([sa, mgr]); db.session.commit()
        db.session.add_all([
            PushSubscription(user_id=sa.id, endpoint="https://push/sa1", p256dh="k", auth="a"),
            PushSubscription(user_id=sa.id, endpoint="https://push/sa2", p256dh="k", auth="a"),
            PushSubscription(user_id=mgr.id, endpoint="https://push/mgr", p256dh="k", auth="a"),
        ])
        db.session.commit()


def test_deliver_only_super_admin_subs(app):
    _seed(app)
    with app.app_context():
        with patch("app.push.webpush.webpush") as m:
            wp.deliver_lockout("t", "b", "/")
        sent = {c.kwargs["subscription_info"]["endpoint"] for c in m.call_args_list}
        assert sent == {"https://push/sa1", "https://push/sa2"}  # 不含 manager


def test_deliver_deletes_dead_subscription(app):
    from pywebpush import WebPushException
    _seed(app)

    class _Resp:
        status_code = 410

    def _side(*a, **k):
        if k["subscription_info"]["endpoint"] == "https://push/sa1":
            raise WebPushException("gone", response=_Resp())

    with app.app_context():
        with patch("app.push.webpush.webpush", side_effect=_side):
            wp.deliver_lockout("t", "b", "/")
        eps = {s.endpoint for s in PushSubscription.query.all()}
        assert "https://push/sa1" not in eps        # 410 → 已刪
        assert "https://push/sa2" in eps


def test_notify_lockout_noop_when_disabled(app):
    app.config["VAPID_PUBLIC_KEY"] = ""
    app.config["VAPID_PRIVATE_KEY"] = ""
    with app.app_context():
        with patch("app.push.webpush.send_to_super_admins") as m:
            wp.notify_lockout("detail")
        m.assert_not_called()


def test_notify_lockout_sends_when_enabled(app):
    with app.app_context():
        with patch("app.push.webpush.send_to_super_admins") as m:
            wp.notify_lockout("detail")
        m.assert_called_once()
