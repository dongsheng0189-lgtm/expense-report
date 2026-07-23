import pytest
from app import create_app


class _Cfg:
    TESTING = True
    APP_ENV = "test"
    SECRET_KEY = "test-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    CLOUDFLARE_SHARED_SECRET = "cf-secret-xyz"
    CLOUDFLARE_ORIGIN_VERIFY_HEADER = "X-Origin-Verify"
    HSTS_ENABLED = False


@pytest.fixture
def app():
    return create_app(_Cfg)


def test_is_from_cloudflare_true_when_secret_matches(app):
    from app.security.edge import is_from_cloudflare
    with app.test_request_context(headers={"X-Origin-Verify": "cf-secret-xyz"}):
        assert is_from_cloudflare() is True


def test_is_from_cloudflare_false_when_header_missing_or_wrong(app):
    from app.security.edge import is_from_cloudflare
    with app.test_request_context(headers={"X-Origin-Verify": "wrong"}):
        assert is_from_cloudflare() is False
    with app.test_request_context():
        assert is_from_cloudflare() is False


def test_real_ip_uses_cf_connecting_ip_only_when_cloudflare(app):
    from app.security.edge import get_real_client_ip
    # 經 CF：採信 CF-Connecting-IP
    with app.test_request_context(
        headers={"X-Origin-Verify": "cf-secret-xyz", "CF-Connecting-IP": "203.0.113.9"},
        environ_base={"REMOTE_ADDR": "10.0.0.1"},
    ):
        assert get_real_client_ip() == "203.0.113.9"
    # 未經 CF：忽略 CF-Connecting-IP（可能偽造），用 remote_addr
    with app.test_request_context(
        headers={"CF-Connecting-IP": "203.0.113.9"},
        environ_base={"REMOTE_ADDR": "10.0.0.1"},
    ):
        assert get_real_client_ip() == "10.0.0.1"


def test_real_ip_falls_back_to_remote_addr_when_secret_unset():
    from app.security.edge import get_real_client_ip

    class _NoCF(_Cfg):
        CLOUDFLARE_SHARED_SECRET = ""

    app = create_app(_NoCF)
    with app.test_request_context(
        headers={"X-Origin-Verify": "anything", "CF-Connecting-IP": "203.0.113.9"},
        environ_base={"REMOTE_ADDR": "10.0.0.1"},
    ):
        assert get_real_client_ip() == "10.0.0.1"


def test_direct_origin_blocked_when_secret_set(app):
    c = app.test_client()
    # 非豁免路徑（/）無 CF 密鑰 header 直連 → CF-only 閘最先跑 → 403（早於路由/裝置閘）
    r = c.get("/", headers={})
    assert r.status_code == 403
    assert r.get_json()["status"] == "forbidden_origin"


def test_cloudflare_request_passes_gate(app):
    c = app.test_client()
    r = c.get("/health", headers={"X-Origin-Verify": "cf-secret-xyz"})
    assert r.status_code == 200  # /health 本就回 200


def test_health_exempt_from_cf_gate(app):
    c = app.test_client()
    # /health 直連（無 CF header）仍放行（Zeabur 健康檢查）
    r = c.get("/health", headers={})
    assert r.status_code == 200


def test_gate_disabled_when_secret_unset():
    class _NoCF(_Cfg):
        CLOUDFLARE_SHARED_SECRET = ""

    app = create_app(_NoCF)
    c = app.test_client()
    r = c.get("/health", headers={})   # 未設密鑰 → 閘停用
    assert r.status_code == 200


def test_security_headers_present(app):
    c = app.test_client()
    r = c.get("/health", headers={"X-Origin-Verify": "cf-secret-xyz"})
    assert r.headers.get("X-Content-Type-Options") == "nosniff"
    assert r.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert r.headers.get("X-Frame-Options") == "DENY"
    assert "frame-ancestors 'none'" in r.headers.get("Content-Security-Policy-Report-Only", "")
    # HSTS_ENABLED=False → 不送 HSTS
    assert r.headers.get("Strict-Transport-Security") is None


def test_hsts_present_when_enabled():
    class _Hsts(_Cfg):
        HSTS_ENABLED = True

    app = create_app(_Hsts)
    c = app.test_client()
    r = c.get("/health", headers={"X-Origin-Verify": "cf-secret-xyz"})
    assert "max-age=" in r.headers.get("Strict-Transport-Security", "")
