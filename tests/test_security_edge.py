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
