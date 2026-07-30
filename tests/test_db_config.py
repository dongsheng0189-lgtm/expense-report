"""DB 連線設定：scheme 正規化 + 連線池韌性（pre_ping/recycle）。

動機：
- Zeabur 內部參照 `${postgresql.DATABASE_URL}` 常給 `postgres://` scheme，
  SQLAlchemy 2.0 只認 `postgresql://` → 切內部參照會啟動失敗。這裡在讀 env
  時就正規化，讓切換不再踩雷。
- 對外 IP / Zeabur 回收閒置連線 → 冷啟或閒置後第一發拿到死連線、卡到逾時。
  postgres 連線加 pool_pre_ping（checkout 前偵測死連線自動重連）+ pool_recycle。
"""
from app.config import Config, TestConfig, normalize_db_url, engine_options


# ---- scheme 正規化 ----

def test_postgres_scheme_normalized_to_postgresql():
    assert normalize_db_url("postgres://u:pw@h:5432/db") == "postgresql://u:pw@h:5432/db"


def test_postgresql_scheme_unchanged():
    url = "postgresql://u:pw@h:5432/db"
    assert normalize_db_url(url) == url


def test_postgresql_driver_scheme_unchanged():
    # 已帶 driver 的不動（例：postgresql+psycopg2://）
    url = "postgresql+psycopg2://u:pw@h/db"
    assert normalize_db_url(url) == url


def test_sqlite_scheme_unchanged():
    assert normalize_db_url("sqlite:///dev.db") == "sqlite:///dev.db"


def test_normalize_only_rewrites_scheme_not_body():
    # body 內出現 postgres 字樣（如密碼）不被誤改
    assert normalize_db_url("postgres://user:postgres@h/db") == "postgresql://user:postgres@h/db"


# ---- 連線池韌性 ----

def test_engine_options_for_postgres_enables_pre_ping():
    opts = engine_options("postgresql://u:pw@h/db")
    assert opts.get("pool_pre_ping") is True
    assert opts.get("pool_recycle", 0) > 0


def test_engine_options_for_sqlite_is_empty():
    # SQLite（含 :memory:）用 SingletonThreadPool，不吃 QueuePool 參數 → 一律空 dict
    assert engine_options("sqlite:///dev.db") == {}
    assert engine_options("sqlite:///:memory:") == {}


# ---- Config 有正確接線 ----

def test_config_engine_options_match_its_uri():
    assert Config.SQLALCHEMY_ENGINE_OPTIONS == engine_options(Config.SQLALCHEMY_DATABASE_URI)


def test_test_config_uses_sqlite_and_empty_engine_options():
    assert TestConfig.SQLALCHEMY_DATABASE_URI.startswith("sqlite")
    assert TestConfig.SQLALCHEMY_ENGINE_OPTIONS == {}
