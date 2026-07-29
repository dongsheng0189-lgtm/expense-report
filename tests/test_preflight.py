"""prod 啟動預檢：缺關鍵環境設定時啟動即失敗、log 點名，且訊息不外洩密鑰值。"""
import pytest

from app import create_app
from app.preflight import check_production_config


BASE_OK = {
    "SECRET_KEY": "a-real-secret",
    "SQLALCHEMY_DATABASE_URI": "postgresql://u:pw@db/expense",
    "STORAGE_BACKEND": "mock",
}


def _cfg(**over):
    c = dict(BASE_OK)
    c.update(over)
    return c


# ---- 純函式 check_production_config ----

def test_fully_configured_has_no_problems():
    assert check_production_config(_cfg()) == []


def test_sqlite_db_is_flagged():
    probs = check_production_config(_cfg(SQLALCHEMY_DATABASE_URI="sqlite:///dev.db"))
    assert any("DATABASE_URL" in p or "SQLite" in p for p in probs)


def test_empty_db_is_flagged():
    assert check_production_config(_cfg(SQLALCHEMY_DATABASE_URI="")) != []


def test_postgres_scheme_without_ql_is_flagged():
    # SQLAlchemy 2.0 不吃 postgres://（要 postgresql://）——常見 Zeabur 給的字串陷阱
    probs = check_production_config(_cfg(SQLALCHEMY_DATABASE_URI="postgres://u:pw@db/x"))
    assert any("postgresql" in p for p in probs)


def test_postgresql_scheme_is_ok():
    assert check_production_config(_cfg(SQLALCHEMY_DATABASE_URI="postgresql://u:pw@db/x")) == []


def test_insecure_secret_key_is_flagged():
    probs = check_production_config(_cfg(SECRET_KEY="dev-insecure-key"))
    assert any("SECRET_KEY" in p for p in probs)


def test_r2_backend_missing_endpoint_is_flagged():
    probs = check_production_config(_cfg(
        STORAGE_BACKEND="r2", R2_ENDPOINT="",
        R2_BUCKET="b", R2_ACCESS_KEY_ID="k", R2_SECRET_ACCESS_KEY="s"))
    assert any("R2_ENDPOINT" in p for p in probs)


def test_r2_backend_fully_set_is_ok():
    assert check_production_config(_cfg(
        STORAGE_BACKEND="r2",
        R2_ENDPOINT="https://x.r2.cloudflarestorage.com",
        R2_BUCKET="b", R2_ACCESS_KEY_ID="k", R2_SECRET_ACCESS_KEY="s")) == []


def test_mock_backend_skips_r2_checks():
    # STORAGE_BACKEND 非 r2 時，不因缺 R2_* 而報問題
    assert check_production_config(_cfg(STORAGE_BACKEND="mock")) == []


def test_messages_never_leak_secret_values():
    probs = check_production_config(_cfg(
        SECRET_KEY="dev-insecure-key",
        SQLALCHEMY_DATABASE_URI="postgresql://u:SUPERSECRET@db/x",
        STORAGE_BACKEND="r2", R2_ENDPOINT="",
        R2_BUCKET="b", R2_ACCESS_KEY_ID="AKIA-LEAK",
        R2_SECRET_ACCESS_KEY="SECRET-LEAK"))
    blob = " ".join(probs)
    assert "SUPERSECRET" not in blob
    assert "SECRET-LEAK" not in blob
    assert "AKIA-LEAK" not in blob


# ---- create_app 整合：production 缺設定 → RuntimeError ----

class _ProdBase:
    APP_ENV = "production"
    TESTING = False
    SECRET_KEY = "a-real-secret"
    SQLALCHEMY_DATABASE_URI = "postgresql://u:pw@db/expense"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    STORAGE_BACKEND = "mock"


def test_create_app_raises_when_prod_db_is_sqlite():
    class C(_ProdBase):
        SQLALCHEMY_DATABASE_URI = "sqlite:///dev.db"
    with pytest.raises(RuntimeError):
        create_app(C)


def test_create_app_raises_when_prod_r2_incomplete():
    class C(_ProdBase):
        STORAGE_BACKEND = "r2"
        R2_ENDPOINT = ""
        R2_BUCKET = ""
        R2_ACCESS_KEY_ID = ""
        R2_SECRET_ACCESS_KEY = ""
    with pytest.raises(RuntimeError):
        create_app(C)


def test_create_app_ok_when_prod_fully_configured():
    class C(_ProdBase):
        STORAGE_BACKEND = "r2"
        R2_ENDPOINT = "https://x.r2.cloudflarestorage.com"
        R2_BUCKET = "b"
        R2_ACCESS_KEY_ID = "k"
        R2_SECRET_ACCESS_KEY = "s"
    app = create_app(C)
    assert app is not None
