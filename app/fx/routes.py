from flask import Blueprint, current_app, jsonify, request, session

from app.extensions import db
from app.fx.service import get_rates, BASE, CURRENCIES
from app.models.user import User

fx_bp = Blueprint("fx", __name__)


def _identity():
    """已登入者的基本資料；未登入或帳號已停用回 None（與 web.index() 原本那段等價）。"""
    uid = session.get("user_id")
    if not uid:
        return None
    u = db.session.get(User, uid)
    if not (u and u.active):
        return None
    return {"id": u.id, "name": u.name, "role": u.role, "store_id": u.store_id}


def _boot_block(device, uid):
    """開機設定。原本放在 index.html 的 #app-config，改由這裡帶回。

    搬出 HTML 的理由：`/` 要能安全進 Service Worker 快取，就不能帶「這台裝置有沒有被
    核准」這種 per-device 狀態——快取之後，新核准的裝置會拿到沒有暗號雜湊的舊 HTML，
    打暗號完全沒反應。順帶好處是 HTML 原始碼裡不再出現暗號雜湊。
    """
    # local import 避開 app.web ↔ app.fx 的循環匯入
    from app.auth.gates import is_seed_mode
    from app.devices.routes import is_device_authorized
    from app.web.routes import _secret_hash, _accountant_secret_hash

    seed = is_seed_mode()
    approved = is_device_authorized(uid)
    return {
        "seed_mode": seed,
        "secret_hash": _secret_hash() if (seed or approved) else None,
        "accountant_secret_hash": _accountant_secret_hash() if (seed or approved) else None,
        "identity": _identity(),
        "e2e": bool(current_app.config.get("E2E_LOGIN_BYPASS")),
        "report_url": current_app.config.get("JS_REPORT") or "js/report_entry.js",
        "device": {"approved": device.is_approved, "revoked": device.is_revoked},
    }


@fx_bp.get("/api/v1/fx")
def fx():
    """計算機的匯率——同時是這個 App 的開機端點。

    未解鎖階段只准出現「計算機該有的」請求（使用者裁決），所以裝置註冊與 per-device
    開機設定都併進這一支：不另開路徑、少一趟往返，也讓 HTML 變成完全靜態、可安全快取。
    語意上確實是一魚兩吃，但本專案偽裝優先（同 `<title>計算機</title>`、暗號藏在 `=` 鍵）。
    """
    from app.devices.routes import touch_device_from_request, _set_uid_cookie
    device, uid = touch_device_from_request(device_name=request.headers.get("User-Agent"),
                                            body_uid=request.args.get("u"))
    rates, fetched_at = get_rates()
    payload = {"status": "ok" if rates is not None else "unavailable",
               "base": BASE, "currencies": CURRENCIES}
    if rates is not None:
        payload.update(rates=rates, fetched_at=fetched_at)
    payload["boot"] = _boot_block(device, uid)

    resp = jsonify(**payload)
    resp.headers["Cache-Control"] = "no-store"   # 帶 per-device 資料，絕不可被快取
    _set_uid_cookie(resp, uid)
    return resp
