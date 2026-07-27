# tests/test_lockout_notifies_push.py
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


def test_lockout_calls_notify_once(app):
    with app.app_context():
        with patch("app.push.webpush.notify_lockout") as m:
            locked = False
            for _ in range(5):   # 門檻 5 次
                locked = lockout.record_failure("devX|1.1.1.1", detail="pin fail")
            assert locked is True
            m.assert_called_once()


def test_single_failure_does_not_notify(app):
    with app.app_context():
        with patch("app.push.webpush.notify_lockout") as m:
            lockout.record_failure("devY|2.2.2.2", detail="pin fail")
            m.assert_not_called()


def test_notify_error_does_not_break_lockout(app):
    with app.app_context():
        with patch("app.push.webpush.notify_lockout", side_effect=RuntimeError("boom")):
            locked = False
            for _ in range(5):
                locked = lockout.record_failure("devZ|3.3.3.3", detail="pin fail")
            assert locked is True   # 推播爆炸不影響鎖定結果
