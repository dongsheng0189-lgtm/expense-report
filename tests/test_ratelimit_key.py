from app import create_app


class _Cfg:
    TESTING = True
    APP_ENV = "test"
    SECRET_KEY = "t"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    CLOUDFLARE_SHARED_SECRET = "cf-secret"
    CLOUDFLARE_ORIGIN_VERIFY_HEADER = "X-Origin-Verify"


def test_limiter_key_uses_real_client_ip():
    from app.extensions import _client_ip_key
    app = create_app(_Cfg)
    # 經 CF：key = CF-Connecting-IP，而非 remote_addr
    with app.test_request_context(
        headers={"X-Origin-Verify": "cf-secret", "CF-Connecting-IP": "203.0.113.7"},
        environ_base={"REMOTE_ADDR": "10.0.0.1"},
    ):
        assert _client_ip_key() == "203.0.113.7"
    # 未經 CF：退回 remote_addr
    with app.test_request_context(environ_base={"REMOTE_ADDR": "10.0.0.1"}):
        assert _client_ip_key() == "10.0.0.1"
