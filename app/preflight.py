"""Production 啟動預檢。

在 APP_ENV=production 啟動時檢查關鍵環境設定是否齊全，缺就讓 create_app
拋 RuntimeError（gunicorn 起不來、問題直接顯示在部署 log），而不是等使用者
踩到才 500。動機：prod 常見「環境變數漏設/名字打錯」→ 程式靜默退回不安全預設
（DB 退回容器內暫時性 SQLite、R2 endpoint 空字串），難以察覺。

安全：訊息只點名「哪個設定缺/不對」，一律不輸出密鑰或連線字串的值
（連線字串含密碼、R2 金鑰為機密），避免把機密寫進 log。
"""

# STORAGE_BACKEND=r2 時，R2Storage 實際會用到的必填欄位（見 app/storage/r2.py）
_R2_REQUIRED_KEYS = (
    "R2_ENDPOINT",
    "R2_BUCKET",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
)


def check_production_config(config):
    """回傳問題描述清單（空清單＝設定齊全）。

    config：dict 或 Flask app.config 皆可（只用到 .get）。
    每則問題都是可讀中文，且不含任何密鑰/連線字串的實際值。
    """
    problems = []

    # SECRET_KEY：未設或仍是不安全預設
    if config.get("SECRET_KEY") in (None, "", "dev-insecure-key"):
        problems.append("SECRET_KEY 未設定或仍為不安全預設值")

    # DB：未設或指向暫時性 SQLite（prod 需持久化 PostgreSQL；不印出連線字串以免露密碼）
    uri = config.get("SQLALCHEMY_DATABASE_URI") or ""
    if not uri or uri.startswith("sqlite"):
        problems.append(
            "DATABASE_URL 未設定或指向暫時性 SQLite；prod 需持久化 PostgreSQL"
            "（否則容器重啟資料即清空）"
        )
    elif uri.startswith("postgres://"):
        # SQLAlchemy 2.0 只認 postgresql://；postgres:// 會連線失敗。不印出 uri（含密碼）。
        problems.append(
            "DATABASE_URL 用了 postgres:// scheme；SQLAlchemy 2.0 需改成 postgresql://"
        )

    # 儲存：STORAGE_BACKEND=r2 時各 R2_* 必填（只判有無、不印值）
    if config.get("STORAGE_BACKEND") == "r2":
        for key in _R2_REQUIRED_KEYS:
            val = config.get(key)
            if not (val and str(val).strip()):
                problems.append(f"{key} 未設定（STORAGE_BACKEND=r2 需要它）")

    return problems
