# 2026-07-31：鎖死改「不自動解、只有經理能解」後，推播被判定多此一舉並移除呼叫。
# 本檔原名 test_lockout_notifies_push.py（斷言「有呼叫 notify_lockout」），
# 依新設計整份改寫為「斷言不呼叫」，並改檔名反映新語意。
import pytest
from unittest.mock import patch
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.security import lockout


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
    yield app


def test_lockout_does_not_call_notify(app):
    with app.app_context():
        with patch("app.push.webpush.notify_lockout") as m:
            locked = False
            for _ in range(5):   # 門檻 5 次
                locked = lockout.record_failure("devX|1.1.1.1", detail="pin fail")
            assert locked is True
            m.assert_not_called()


def test_lockout_still_writes_security_event_without_push(app):
    from app.models.security_event import SecurityEvent
    with app.app_context():
        with patch("app.push.webpush.notify_lockout") as m:
            for _ in range(5):
                lockout.record_failure("devY|2.2.2.2", detail="pin fail")
            m.assert_not_called()
        assert SecurityEvent.query.filter_by(event_type="login_lockout").count() == 1
