from datetime import datetime, timezone, timedelta
import pytest
from app import create_app
from app.extensions import db


class _Cfg:
    TESTING = True
    APP_ENV = "test"
    SECRET_KEY = "t"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    LOGIN_MAX_FAILS = 5
    LOGIN_FAIL_WINDOW_SECONDS = 600
    LOGIN_LOCK_SECONDS = 1800


@pytest.fixture
def app():
    app = create_app(_Cfg)
    with app.app_context():
        db.create_all()
        yield app


def test_locks_after_max_fails_and_writes_event(app):
    from app.security.lockout import record_failure, check_locked
    from app.models.security_event import SecurityEvent
    with app.test_request_context():
        k = "dev1|203.0.113.5"
        for i in range(4):
            assert record_failure(k, "wrong_password") is False
            assert check_locked(k) is None
        # 第 5 次達門檻 → 剛鎖
        assert record_failure(k, "wrong_password") is True
        assert check_locked(k) is not None
        # 寫了一筆 login_lockout 事件
        assert SecurityEvent.query.filter_by(event_type="login_lockout").count() == 1


def test_success_clears_attempts(app):
    from app.security.lockout import record_failure, clear_attempts, check_locked
    with app.test_request_context():
        k = "dev2|203.0.113.6"
        for _ in range(4):
            record_failure(k, "x")
        clear_attempts(k)
        # 清空後再失敗 4 次仍不鎖
        for _ in range(4):
            assert record_failure(k, "x") is False
        assert check_locked(k) is None


def test_window_expiry_resets_count(app, monkeypatch):
    from app.security import lockout
    from app.models.login_lock import LoginLock
    with app.test_request_context():
        k = "dev3|203.0.113.7"
        for _ in range(4):
            lockout.record_failure(k, "x")
        # 手動把 window_start 撥到窗外
        row = LoginLock.query.filter_by(key=k).first()
        row.window_start = datetime.now(timezone.utc) - timedelta(seconds=700)
        db.session.commit()
        # 下一次失敗視為新窗第一次 → 不鎖
        assert lockout.record_failure(k, "x") is False


def test_backoff_second_lock_longer(app):
    from app.security import lockout
    from app.models.login_lock import LoginLock
    with app.test_request_context():
        k = "dev4|203.0.113.8"
        for _ in range(5):
            lockout.record_failure(k, "x")
        row = LoginLock.query.filter_by(key=k).first()
        first_lock = row.locked_until
        assert row.lock_count == 1
        # 模擬鎖過期後再犯 → 第二次鎖更久（lock_count=2）
        row.locked_until = datetime.now(timezone.utc) - timedelta(seconds=1)
        row.window_start = None
        row.fail_count = 0
        db.session.commit()
        for _ in range(5):
            lockout.record_failure(k, "x")
        row = LoginLock.query.filter_by(key=k).first()
        assert row.lock_count == 2
