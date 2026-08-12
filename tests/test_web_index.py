import numpy as np

from app.extensions import db
from app.models.user import User
from app.models.device import Device

# 2026-08-12：per-device 設定（seedMode / secretHash / identity）已從 index.html 的
# #app-config 搬到 GET /api/v1/fx 的 boot 區塊——`/` 要能安全進 SW 快取就不能帶裝置狀態。
# 那幾條斷言**沒有消失，是搬到 tests/test_fx_boot.py**（同名情境逐條對應）。
# 這支只留「`/` 這一頁本身」的行為。


def test_index_renders(app):
    with app.app_context():
        db.create_all()
    r = app.test_client().get("/")
    assert r.status_code == 200
    assert b"calc-app" in r.data          # 計算機外殼由伺服器直接吐，首次繪製不必等 JS


def _make_non_seed():
    sa = User(name="業主", role="super_admin")
    sa.set_password("pw")
    sa.face_encoding = np.zeros(128, dtype=np.float64).tobytes()
    db.session.add(sa)
    db.session.add(Device(client_uid="devOK", is_approved=True))
    db.session.commit()
    return sa.id


def test_index_exempt_even_when_device_unapproved(app):
    with app.app_context():
        db.create_all()
        _make_non_seed()
    c = app.test_client()
    c.set_cookie("device_uid", "bad")
    assert c.get("/").status_code == 200  # '/' 豁免 device gate


def test_sw_served_at_root(app):
    with app.app_context():
        db.create_all()
    r = app.test_client().get("/sw.js")
    assert r.status_code == 200
    assert "javascript" in r.headers["Content-Type"]


def test_index_uses_bundle_when_present(app):
    with app.app_context():
        db.create_all()
    app.config["JS_BUNDLE"] = "js/calc.js"
    html = app.test_client().get("/").get_data(as_text=True)
    assert "/static/js/calc.js" in html
    assert "js/main.js" not in html
    assert "js/bootstrap.js" not in html


def test_index_falls_back_to_modules_without_bundle(app):
    with app.app_context():
        db.create_all()
    app.config["JS_BUNDLE"] = None
    html = app.test_client().get("/").get_data(as_text=True)
    assert "/static/js/bootstrap.js" in html
    assert "/static/js/main.js" in html
    assert "js/calc.js" not in html


def test_index_has_no_per_device_data(client):
    """`/` 要能安全進 SW 快取 ⇒ 不得帶任何 per-device 狀態。

    2026-08-12：per-device 設定改由 GET /api/v1/fx 帶回（app/fx/routes.py::_boot_block）。
    這條同時擋掉「暗號雜湊出現在 HTML 原始碼裡」這個既有的暴露面。
    """
    html = client.get("/").get_data(as_text=True)
    assert 'id="app-config"' not in html
    assert "secretHash" not in html
    assert "accountantSecretHash" not in html
