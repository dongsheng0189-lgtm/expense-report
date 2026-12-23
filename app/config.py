import os
from datetime import timedelta


def normalize_db_url(url):
    """把 `postgres://` scheme 正規化成 `postgresql://`。

    SQLAlchemy 2.0 只認 `postgresql://`；而 Zeabur 內部參照
    `${postgresql.DATABASE_URL}`（及 Heroku 等）常給 `postgres://` 開頭，
    直接用會連線失敗。只改 scheme 前綴、不動連線字串其餘部分（密碼可能含
    "postgres" 字樣，故用前綴比對而非全域取代）。
    """
    prefix = "postgres://"
    if url.startswith(prefix):
        return "postgresql://" + url[len(prefix):]
    return url


def engine_options(url):
    """依 DB 類型回傳 SQLAlchemy engine 選項。

    Postgres：開 pool_pre_ping（checkout 前偵測死連線並重連）+ pool_recycle
    （主動回收接近閒置斷線窗的連線）。治「對外 IP / Zeabur 回收閒置連線 →
    冷啟或閒置後第一發拿到死連線、卡到逾時」。
    SQLite（含 :memory:）用 SingletonThreadPool，不吃 QueuePool 參數 → 回空 dict。
    """
    if url.startswith("postgresql"):
        return {
            "pool_pre_ping": True,
            "pool_recycle": int(os.environ.get("DB_POOL_RECYCLE", "280")),
        }
    return {}


_DATABASE_URL = normalize_db_url(os.environ.get("DATABASE_URL", "sqlite:///dev.db"))


class Config:
    APP_ENV = os.environ.get("APP_ENV", "development")
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-insecure-key")
    SQLALCHEMY_DATABASE_URI = _DATABASE_URL
    SQLALCHEMY_ENGINE_OPTIONS = engine_options(_DATABASE_URL)
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # 靜態檔不長快取：改成 no-cache（每次載入向伺服器 revalidate，未變回 304）。
    # 根治 PWA 吃舊 JS——瀏覽器 HTTP 快取不再壓著舊檔（配合 sw.js 的 network-first + cache:reload）。
    SEND_FILE_MAX_AGE_DEFAULT = 0
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
    PERMANENT_SESSION_LIFETIME = timedelta(minutes=35)

    # 隱蔽登入暗號（可經 env 改；預設 078*2）
    EXPENSE_TRIGGER_CODE = os.environ.get("EXPENSE_TRIGGER_CODE", "078*2")
    # 開發專用：跳過密碼/人臉的一鍵登入捷徑。production 一律無效，且需明設此旗標才註冊路由。
    E2E_LOGIN_BYPASS = os.environ.get("E2E_LOGIN_BYPASS", "").lower() in ("1", "true", "yes")
    # 客戶端開機耗時回報（/api/v1/boot-timing）。診斷完可設 false 關掉，不必改程式碼。
    CLIENT_TIMING_ENABLED = os.environ.get("CLIENT_TIMING_ENABLED", "true").lower() != "false"
    # 匯率
    FX_API_URL = os.environ.get("FX_API_URL", "https://open.er-api.com/v6/latest/USD")
    FX_TTL_SECONDS = int(os.environ.get("FX_TTL_SECONDS", str(6 * 3600)))
    FX_FETCH_TIMEOUT = int(os.environ.get("FX_FETCH_TIMEOUT", "8"))

    # 儲存（R2 / mock）
    STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "mock")
    R2_ACCOUNT_ID = os.environ.get("R2_ACCOUNT_ID", "")
    R2_ACCESS_KEY_ID = os.environ.get("R2_ACCESS_KEY_ID", "")
    R2_SECRET_ACCESS_KEY = os.environ.get("R2_SECRET_ACCESS_KEY", "")
    R2_BUCKET = os.environ.get("R2_BUCKET", "")
    R2_ENDPOINT = os.environ.get("R2_ENDPOINT", "")
    R2_URL_EXPIRE_SECONDS = int(os.environ.get("R2_URL_EXPIRE_SECONDS", "300"))

    # OCR
    OCR_PROVIDER = os.environ.get("OCR_PROVIDER", "mock")
    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
    GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
    GEMINI_TIMEOUT = int(os.environ.get("GEMINI_TIMEOUT", "30"))
    # lite 底模預設不思考；-1=動態思考(手寫/難單金額才讀得穩)，0=關閉
    GEMINI_THINKING_BUDGET = int(os.environ.get("GEMINI_THINKING_BUDGET", "-1"))
    GEMINI_MAX_RETRIES = int(os.environ.get("GEMINI_MAX_RETRIES", "3"))
    GEMINI_RETRY_BASE = float(os.environ.get("GEMINI_RETRY_BASE", "0.5"))
    # 自架視覺模型（OCR_PROVIDER=openai_compat）：OpenAI 相容端點，BASE_URL 寫到 /v1 為止。
    # TIMEOUT×重試 3 次要小於 OCR_STALE_SECONDS(120)，否則還在跑的單會被當成卡住而重排。
    OCR_OPENAI_BASE_URL = os.environ.get("OCR_OPENAI_BASE_URL", "")
    OCR_OPENAI_MODEL = os.environ.get("OCR_OPENAI_MODEL", "")
    OCR_OPENAI_API_KEY = os.environ.get("OCR_OPENAI_API_KEY", "")
    OCR_OPENAI_TIMEOUT = int(os.environ.get("OCR_OPENAI_TIMEOUT", "35"))
    OCR_MAX_ROUNDS = int(os.environ.get("OCR_MAX_ROUNDS", "3"))
    # 每個 gunicorn worker 同時跑幾筆 OCR。自架模型：worker 數 × 這個值 不要超過模型伺服器
    # 一次能處理的張數（llama.cpp 的 slot 數），所以 openai_compat 預設 1；雲端 API 維持 4。
    # 自架模型排隊會比較久：OCR_STALE_SECONDS / OCR_RESCHEDULE_THROTTLE_SECONDS 要大於
    # 「一批上傳排到最後一張的等待時間」，否則還在排隊的單會被重排一次（多抓一次原圖）。
    OCR_WORKER_THREADS = int(os.environ.get("OCR_WORKER_THREADS")
                             or (1 if OCR_PROVIDER == "openai_compat" else 4))
    # 暫存區/燈號
    OCR_STALE_SECONDS = int(os.environ.get("OCR_STALE_SECONDS", "120"))
    OCR_RESCHEDULE_THROTTLE_SECONDS = int(os.environ.get("OCR_RESCHEDULE_THROTTLE_SECONDS", "120"))
    GREEN_THRESHOLD = float(os.environ.get("GREEN_THRESHOLD", "0.85"))
    EXPENSE_OCR_SYNC = os.environ.get("EXPENSE_OCR_SYNC", "false").lower() == "true"

    # Cloudflare 邊緣信任：Transform Rule 在「CF→原站」加的共享密鑰 header 值。
    # 空值＝未部署在 CF 後（dev/local）→ CF-only 閘停用、真實 IP 退回 remote_addr。
    CLOUDFLARE_SHARED_SECRET = os.environ.get("CLOUDFLARE_SHARED_SECRET", "")
    # Web Push 推播（P2-c）。金鑰自產一次、走 Zeabur env；未設則推播自動關閉。
    VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")
    VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")
    VAPID_SUBJECT = os.environ.get("VAPID_SUBJECT", "mailto:admin@example.com")
    WEBPUSH_TIMEOUT = int(os.environ.get("WEBPUSH_TIMEOUT", "10"))
    CLOUDFLARE_ORIGIN_VERIFY_HEADER = os.environ.get("CLOUDFLARE_ORIGIN_VERIFY_HEADER", "X-Origin-Verify")
    # HSTS 只在 prod 開（避免本機 https 被釘）。
    HSTS_ENABLED = os.environ.get("HSTS_ENABLED", "false").lower() == "true"

    # 登入鎖定：連續失敗門檻/窗口/鎖定秒數（指數退避重犯加倍）。
    LOGIN_MAX_FAILS = int(os.environ.get("LOGIN_MAX_FAILS", "5"))
    LOGIN_FAIL_WINDOW_SECONDS = int(os.environ.get("LOGIN_FAIL_WINDOW_SECONDS", "600"))   # 10 分鐘
    # 2026-07-31：登入鎖改永久（只有經理解鎖），移除原 LOGIN_LOCK_SECONDS 自動解時長

    # 重驗鎖：閒置超過此秒數即需重驗 PIN（<閒置完全登出 1800）。
    REAUTH_LOCK_SECONDS = int(os.environ.get("REAUTH_LOCK_SECONDS", "300"))
    # 重驗鎖總開關：預設「關」（使用者 2026-07-29 要求先關閉此功能，程式碼保留）。
    # 要重新啟用：設環境變數 REAUTH_LOCK_ENABLED=true（或把預設改回 true）。
    # 關閉時只影響「閒置後重輸 PIN」；閒置 1800s 完全登出仍照常。相關程式：
    # app/auth/gates.py:_idle_gate、app/auth/routes.py:/auth/reverify、前端 reauth_lock.js（皆保留）。
    REAUTH_LOCK_ENABLED = os.environ.get("REAUTH_LOCK_ENABLED", "false").lower() in ("1", "true", "yes")
    # 閒置完全登出門檻（秒）：預設 15 分鐘（使用者 2026-07-29 由 30 分改為 15 分）。
    IDLE_MAX_SECONDS = int(os.environ.get("IDLE_MAX_SECONDS", str(15 * 60)))
    # 建帳號必須錄臉：預設開（帳號皆需臉登入，避免建出無法登入的帳號）。可用環境變數關閉。
    REQUIRE_FACE_ON_CREATE = os.environ.get("REQUIRE_FACE_ON_CREATE", "true").lower() in ("1", "true", "yes")

    # 地點閘（IP 白名單）：預設關；prod 設 true 才啟用。
    LOCATION_GATE_ENABLED = os.environ.get("LOCATION_GATE_ENABLED", "false").lower() == "true"

    # CSRF Origin 檢查：除 request.host 外額外信任的 origin host 清單（逗號分隔，預設空）。
    # prod 若 CF/Zeabur 改寫 Host 或未來多網域，填公開網域即可，免改碼重部署。
    CSRF_TRUSTED_ORIGINS = os.environ.get("CSRF_TRUSTED_ORIGINS", "")

    # 會計專屬 Authenticator（TOTP）登入：Fernet 金鑰（urlsafe base64 32 bytes，`Fernet.generate_key()`
    # 產生、prod 設環境變數保密）。未設則 TOTP 設定/驗證停用（totp_enabled() 回 False，不得 500）。
    TOTP_ENCRYPTION_KEY = os.environ.get("TOTP_ENCRYPTION_KEY", "")
    # 會計暗號（計算機序列 0÷64=，因無 AC 清除故完整雜湊）。與一般 EXPENSE_TRIGGER_CODE 並存。
    ACCOUNTANT_TRIGGER_CODE = os.environ.get("ACCOUNTANT_TRIGGER_CODE", "0/64")
    # 會計閒置完全登出門檻（秒）：預設 30 分鐘（其他角色維持 IDLE_MAX_SECONDS＝15 分）。
    ACCOUNTANT_IDLE_MAX_SECONDS = int(os.environ.get("ACCOUNTANT_IDLE_MAX_SECONDS", "1800"))


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_ENGINE_OPTIONS = {}
    EXPENSE_OCR_SYNC = True
    OCR_PROVIDER = "mock"
    # 既有測試多以 API 建帳號、不帶臉；預設關閉此要求以免波及。專門測試自行開啟驗證。
    REQUIRE_FACE_ON_CREATE = False
