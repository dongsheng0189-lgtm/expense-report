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
        second_lock = row.locked_until
        # 兩次都轉 aware 再比（sqlite 取回可能 naive）
        from datetime import timezone as _tz
        fl = first_lock if first_lock.tzinfo else first_lock.replace(tzinfo=_tz.utc)
        sl = second_lock if second_lock.tzinfo else second_lock.replace(tzinfo=_tz.utc)
        # 第二次鎖到期時間應晚於第一次（退避加倍）
        assert sl > fl


def test_record_failure_writes_single_event_on_lock(app):
    from app.security.lockout import record_failure
    from app.models.security_event import SecurityEvent
    with app.test_request_context():
        k = "devLock|203.0.113.9"
        results = [record_failure(k, "wrong_password") for _ in range(5)]
        # 恰好第 5 次（跨門檻）回 True，前 4 次 False
        assert results == [False, False, False, False, True]
        # 只寫一筆事件（跨門檻去重）
        assert SecurityEvent.query.filter_by(event_type="login_lockout").count() == 1


def test_verify_locks_after_5_wrong_and_returns_429(app):
    from app.models.user import User
    from app.models.store import Store
    with app.app_context():
        s = Store(name="TP", code="TP"); db.session.add(s); db.session.flush()
        u = User(name="e", role="employee", store_id=s.id); u.set_password("111111")
        db.session.add(u); db.session.commit()
    c = app.test_client()
    for _ in range(5):
        r = c.post("/auth/verify", json={"password": "000000", "face_image": "data:x"})
        assert r.status_code == 200            # wrong_password 仍 200（JSON status）
        assert r.get_json()["status"] == "wrong_password"
    # 第 6 次 → 鎖定 429
    r = c.post("/auth/verify", json={"password": "000000", "face_image": "data:x"})
    assert r.status_code == 429
    assert r.get_json()["status"] == "too_many_attempts"


def test_record_failure_noop_when_already_locked(app):
    from app.security.lockout import record_failure
    from app.models.login_lock import LoginLock
    from app.models.security_event import SecurityEvent
    with app.test_request_context():
        k = "devTOCTOU|203.0.113.10"
        for _ in range(5):
            record_failure(k, "x")  # 第 5 次觸鎖：lock_count=1、事件=1、fail_count 歸 0
        row = LoginLock.query.filter_by(key=k).first()
        assert row.lock_count == 1
        assert row.fail_count == 0
        assert SecurityEvent.query.filter_by(event_type="login_lockout").count() == 1
        # 鎖定中再呼叫（模擬 TOCTOU 併發漏過 check_locked）→ noop、不二度觸鎖
        assert record_failure(k, "x") is False
        row = LoginLock.query.filter_by(key=k).first()
        assert row.lock_count == 1
        assert row.fail_count == 0
        assert SecurityEvent.query.filter_by(event_type="login_lockout").count() == 1


def test_pin_correct_states_do_not_count_toward_lock(app):
    # 「密碼已正確」之後的狀態（need_face_enroll）不計入鎖定 → 不誤鎖合法使用者。
    # 連打 6 次正確 PIN（未建臉）應永遠 need_face_enroll，絕不變 429。
    from app.models.user import User
    from app.models.store import Store
    with app.app_context():
        s = Store(name="TP2", code="TP2"); db.session.add(s); db.session.flush()
        u = User(name="e2", role="employee", store_id=s.id); u.set_password("111111")
        db.session.add(u); db.session.commit()  # 不設 face_encoding → need_face_enroll
    c = app.test_client()
    for _ in range(6):
        r = c.post("/auth/verify", json={"password": "111111", "face_image": "data:x"})
        assert r.status_code == 200
        assert r.get_json()["status"] == "need_face_enroll"
