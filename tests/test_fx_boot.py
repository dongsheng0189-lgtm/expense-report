"""/api/v1/fx 兼作開機端點：計算機的匯率 + 裝置註冊 + per-device 開機設定。

為什麼併在一起（2026-08-12 使用者裁決）：
1. 未解鎖階段只該有「計算機該有的」請求——`POST /api/v1/register-device` 是報帳系統的
   行為，翻手機的人看得到；併進 fx 就只剩一支匯率請求，順帶少一趟往返。
2. HTML 一旦要進 SW 快取就**不能再帶 per-device 狀態**：`index()` 原本只在「裝置已核准」
   時才把暗號雜湊塞進 HTML，快取後新核准的裝置會拿到沒有雜湊的舊 HTML → 打暗號沒反應。
"""
from app.extensions import db
from app.models.device import Device
from app.models.user import User


def _setup(app):
    # conftest 不建表，本檔每個測試自己來（與 tests/test_register_device.py 同慣例）
    with app.app_context():
        db.create_all()


def test_fx_still_returns_rates(app, client):
    _setup(app)
    body = client.get("/api/v1/fx").get_json()
    assert body["base"] == "USD"
    assert "currencies" in body


def test_fx_registers_new_device_and_sets_cookie(app, client):
    _setup(app)
    r = client.get("/api/v1/fx")
    assert r.status_code == 200
    assert "device_uid" in r.headers.get("Set-Cookie", "")
    with app.app_context():
        assert Device.query.count() == 1


def test_fx_updates_known_device_without_duplicating(app, client):
    _setup(app)
    with app.app_context():
        db.session.add(Device(client_uid="known", device_name="x"))
        db.session.commit()
    client.set_cookie("device_uid", "known")
    assert client.get("/api/v1/fx").status_code == 200
    with app.app_context():
        assert Device.query.count() == 1
        assert Device.query.one().last_seen_at is not None


def test_boot_block_shape(app, client):
    _setup(app)
    boot = client.get("/api/v1/fx").get_json()["boot"]
    assert set(boot) == {
        "seed_mode", "secret_hash", "accountant_secret_hash",
        "identity", "e2e", "report_url", "device",
    }
    assert set(boot["device"]) == {"approved", "revoked"}


def test_secret_hash_hidden_from_unapproved_device(app, client):
    """seed mode 結束後，未核准的裝置拿不到暗號雜湊（＝維持 index() 原本的守門）。"""
    _setup(app)
    with app.app_context():
        u = User(name="老闆", role="super_admin", active=True)
        u.set_password("123456")
        u.face_encoding = b"x"                 # 有臉才會離開 seed mode
        db.session.add(u)
        db.session.add(Device(client_uid="approved-uid", device_name="x", is_approved=True))
        db.session.commit()

    boot = client.get("/api/v1/fx").get_json()["boot"]      # 新 uid（未核准）
    assert boot["seed_mode"] is False
    assert boot["secret_hash"] is None

    client.set_cookie("device_uid", "approved-uid")
    boot2 = client.get("/api/v1/fx").get_json()["boot"]
    assert boot2["secret_hash"]


def test_fx_is_never_cached(app, client):
    _setup(app)
    # 帶 per-device 資料，絕不可被 CDN/瀏覽器快取
    assert "no-store" in client.get("/api/v1/fx").headers.get("Cache-Control", "")


def test_report_url_defaults_to_source_entry(app, client):
    _setup(app)
    # 本機（無打包產物）要指向原始入口，才維持「改 JS 存檔即生效」
    assert client.get("/api/v1/fx").get_json()["boot"]["report_url"] == "js/report_entry.js"


# ---- 以下四條是從 tests/test_web_index.py 搬過來的（原本鎖 index.html 的 #app-config）----
# per-device 設定搬家後，同樣的行為要在新位置被鎖住，一條都不能少。

def test_seed_mode_true_when_db_empty(app, client):
    _setup(app)
    assert client.get("/api/v1/fx").get_json()["boot"]["seed_mode"] is True


def test_secret_hash_matches_configured_code(app, client):
    import hashlib
    _setup(app)
    boot = client.get("/api/v1/fx").get_json()["boot"]
    assert boot["secret_hash"] == hashlib.sha256(b"078*2").hexdigest()


def test_identity_present_when_logged_in(app, client):
    _setup(app)
    with app.app_context():
        u = User(name="王小明", role="employee")
        u.set_password("p")
        db.session.add(u)
        db.session.commit()
        uid = u.id
    with client.session_transaction() as s:
        s["user_id"] = uid
    ident = client.get("/api/v1/fx").get_json()["boot"]["identity"]
    assert ident["id"] == uid
    assert ident["name"] == "王小明"
    assert ident["role"] == "employee"


def test_identity_none_when_anonymous(app, client):
    _setup(app)
    assert client.get("/api/v1/fx").get_json()["boot"]["identity"] is None
