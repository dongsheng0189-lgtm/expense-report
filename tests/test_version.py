from app.version import get_app_version


def test_env_override_returned_verbatim(monkeypatch):
    # 有設 APP_VERSION 時直接回傳（prod 手動覆寫後路）
    monkeypatch.setenv("APP_VERSION", "abcd")
    assert get_app_version() == "abcd"


def test_falls_back_to_git_or_dashes(monkeypatch):
    # 沒設環境變數時：從 .git/HEAD 讀前 4 碼；取不到則回 "----"
    monkeypatch.delenv("APP_VERSION", raising=False)
    v = get_app_version()
    assert isinstance(v, str)
    assert len(v) == 4
