from flask import Flask, jsonify


def create_app(config_object=None):
    app = Flask(__name__)
    app.config.from_object(config_object or "app.config.Config")

    if not app.testing and app.config.get("APP_ENV") == "production":
        from app.preflight import check_production_config
        problems = check_production_config(app.config)
        for p in problems:
            app.logger.error("[preflight] production 設定問題：%s", p)
        if problems:
            raise RuntimeError(
                "production 環境設定不完整，拒絕啟動：" + "；".join(problems)
            )

    # 啟動時算一次應用程式版本號（避免每次 request 讀檔）
    from app.version import get_app_version
    app.config["APP_VERSION"] = get_app_version()

    # 前端載入模式：打包產物在不在，只在啟動時判斷一次（比照 APP_VERSION）
    import logging
    from app.assets import detect_js_bundle, detect_js_report
    app.config["JS_BUNDLE"] = detect_js_bundle(app.static_folder)
    _mode = (
        "bundle（%s）" % app.config["JS_BUNDLE"]
        if app.config["JS_BUNDLE"]
        else "未打包（45 支 ES module）"
    )
    logging.getLogger("app.assets").warning("[assets] 前端載入模式：%s", _mode)
    # 報帳層是另一個產物（暗號正確才動態載入，見 app/static/js/main.js::loadReport）
    app.config["JS_REPORT"] = detect_js_report(app.static_folder)
    logging.getLogger("app.assets").warning(
        "[assets] 報帳層載入模式：%s", app.config["JS_REPORT"])

    from app.extensions import db, migrate, limiter
    db.init_app(app)
    migrate.init_app(app, db)
    limiter.init_app(app)

    from app import models  # noqa: F401  確保 models 被載入註冊

    # 請求耗時觀測（診斷「冷啟動卡住」用）。gunicorn 預設 access log 不含耗時欄位，
    # 而「慢」不產生 error log，所以不埋這個就查不到任何線索。詳見 app/timing.py。
    from app.timing import init_request_timing, boot_timing_bp
    init_request_timing(app)
    app.register_blueprint(boot_timing_bp)   # /api/v1/boot-timing：客戶端量到的開機耗時

    @app.get("/health")
    def health():
        return jsonify(status="ok")

    @app.cli.command("seed")
    def seed_cmd():
        """Idempotent 種入預設分類與單據類型（entrypoint 於 migrate 後呼叫，確保 prod 有分類可選）。"""
        from app.seeds.seed_categories import seed_categories
        from app.seeds.seed_doc_types import seed_doc_types
        seed_categories()
        seed_doc_types()
        print("[seed] categories + doc_types done")

    from app.auth import auth_bp
    app.register_blueprint(auth_bp)

    from app.devices import device_bp
    app.register_blueprint(device_bp)

    from app.security.edge import register_edge
    register_edge(app)

    from app.auth.gates import register_gates
    register_gates(app)

    from app.face.routes import face_bp
    app.register_blueprint(face_bp)

    from app.admin import admin_bp
    app.register_blueprint(admin_bp)

    from app.web import web_bp
    app.register_blueprint(web_bp)

    from app.fx import fx_bp
    app.register_blueprint(fx_bp)

    from app.expenses import expense_bp
    app.register_blueprint(expense_bp)

    from app.audit import audit_bp
    app.register_blueprint(audit_bp)

    from app.reconcile import reconcile_bp
    app.register_blueprint(reconcile_bp)

    from app.learning.routes import learning_bp
    app.register_blueprint(learning_bp)

    from app.reports import report_bp
    app.register_blueprint(report_bp)

    from app.periods import period_bp
    app.register_blueprint(period_bp)

    # 開發專用一鍵登入捷徑：僅在旗標開啟且非 production 時註冊（prod 連路由都沒有）
    if app.config.get("E2E_LOGIN_BYPASS") and app.config.get("APP_ENV") != "production":
        from app.dev import dev_bp
        app.register_blueprint(dev_bp)

    return app
