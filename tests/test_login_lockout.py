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


def test_no_backoff_locked_until_is_now_not_offset(app):
    # 2026-07-31：改永久鎖後移除指數退避。locked_until 只是「鎖定於此時」的標記
    # （= 觸鎖當下的 now），不再是「now + lock_secs*2^(lock_count-1)」的到期時間。
    # 舊制第一次鎖 lock_count=1 仍會是 now+1800s，故本測試足以區分新舊行為。
    from app.security import lockout
    from app.models.login_lock import LoginLock
    with app.test_request_context():
        k = "dev4|203.0.113.8"
        before = datetime.now(timezone.utc)
        for _ in range(5):
            lockout.record_failure(k, "x")
        after = datetime.now(timezone.utc)
        row = LoginLock.query.filter_by(key=k).first()
        assert row.lock_count == 1
        lu = row.locked_until
        if lu.tzinfo is None:
            lu = lu.replace(tzinfo=timezone.utc)
        # 應落在「呼叫期間」附近，不再被退避（1800s 起跳）往後推
        assert before <= lu <= after + timedelta(seconds=2)


def test_lock_persists_regardless_of_time_elapsed(app):
    # 核心驗收：鎖定不再和 now 比較到期，即使把 locked_until 撥到遙遠的過去，仍應鎖定中。
    from app.security.lockout import record_failure, check_locked
    from app.models.login_lock import LoginLock
    with app.test_request_context():
        k = "devPerm|203.0.113.20"
        for _ in range(5):
            record_failure(k, "x")
        assert check_locked(k) is not None
        row = LoginLock.query.filter_by(key=k).first()
        # 模擬「時間已經過去很久」（遠超過舊制 30 分鐘），鎖定仍不該自動解除
        row.locked_until = datetime.now(timezone.utc) - timedelta(days=365)
        db.session.commit()
        assert check_locked(k) is not None


def test_manager_unlock_clears_lock(app):
    # 唯一解鎖途徑：經理動作（沿用既有解鎖端點邏輯＝刪除該筆 LoginLock）。
    from app.security.lockout import record_failure, check_locked
    from app.models.login_lock import LoginLock
    with app.test_request_context():
        k = "devUnlock|203.0.113.21"
        for _ in range(5):
            record_failure(k, "x")
        assert check_locked(k) is not None
        row = LoginLock.query.filter_by(key=k).first()
        db.session.delete(row)
        db.session.commit()
        assert check_locked(k) is None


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
    body = r.get_json()
    assert body["status"] == "too_many_attempts"
    # 2026-07-31：鎖死不自動解，訊息不再承諾「30 分鐘後」等時間字樣
    assert "分鐘" not in body["message"]
    assert "30" not in body["message"]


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
