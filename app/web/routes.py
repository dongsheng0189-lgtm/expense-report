import hashlib
import os

from flask import (Blueprint, current_app, render_template, request, session,
                   send_from_directory)

from app.auth.gates import is_seed_mode
from app.devices.routes import is_device_authorized, UID_COOKIE_NAME
from app.models.user import User
from app.extensions import db

web_bp = Blueprint("web", __name__)


def _secret_hash():
    code = current_app.config["EXPENSE_TRIGGER_CODE"]
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _accountant_secret_hash():
    code = current_app.config["ACCOUNTANT_TRIGGER_CODE"]
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


@web_bp.get("/")
def index():
    """計算機外殼。**這一頁必須完全不含 per-device 狀態**——它要能進 Service Worker 快取
    （開 App 不必等網路），而快取一份「當時還沒被核准」的 HTML 會讓新核准的裝置打暗號
    沒反應。暗號雜湊／seed mode／identity 一律改由開機那一發 GET /api/v1/fx 帶回
    （見 app/fx/routes.py::_boot_block）。js_bundle 只跟部署有關，與裝置無關，可留。"""
    return render_template(
        "index.html",
        js_bundle=current_app.config.get("JS_BUNDLE"),
    )


@web_bp.get("/sw.js")
def service_worker():
    resp = send_from_directory(
        os.path.join(current_app.root_path, "static"),
        "sw.js",
        mimetype="application/javascript",
    )
    # SW 腳本絕不快取：確保瀏覽器每次都重新檢查、可靠偵測到新版 SW。
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return resp
