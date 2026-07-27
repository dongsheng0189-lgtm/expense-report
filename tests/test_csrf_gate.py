import pytest
from app import create_app
from app.config import TestConfig


class _TrustCfg(TestConfig):
    CSRF_TRUSTED_ORIGINS = "expense.example.com"


@pytest.fixture
def app():
    return create_app(TestConfig)


@pytest.fixture
def trust_app():
    return create_app(_TrustCfg)


def _is_csrf_block(r):
    return r.status_code == 403 and (r.get_json() or {}).get("status") == "csrf_failed"


def test_safe_method_with_cross_site_origin_allowed(app):
    # GET 是 safe 方法：帶跨站 Origin 也不擋
    c = app.test_client()
    r = c.get("/health", headers={"Origin": "https://evil.example"})
    assert not _is_csrf_block(r)


def test_post_without_origin_allowed(app):
    # 無 Origin：交給 SameSite=Lax 兜底，放行
    c = app.test_client()
    r = c.post("/auth/logout")
    assert not _is_csrf_block(r)


def test_post_same_host_origin_allowed(app):
    # Origin host == request.host（測試 client 預設 localhost）→ 放行
    c = app.test_client()
    r = c.post("/auth/logout", headers={"Origin": "http://localhost"})
    assert not _is_csrf_block(r)


def test_post_cross_site_origin_blocked(app):
    # 跨站 Origin → 403 csrf_failed
    c = app.test_client()
    r = c.post("/auth/logout", headers={"Origin": "https://evil.example"})
    assert _is_csrf_block(r)


def test_post_trusted_origin_allowed(trust_app):
    # Origin ∈ CSRF_TRUSTED_ORIGINS → 放行（即使 != request.host）
    c = trust_app.test_client()
    r = c.post("/auth/logout", headers={"Origin": "https://expense.example.com"})
    assert not _is_csrf_block(r)


def test_post_origin_with_port_matches_host(app):
    # host 含 port 的比對：Host 與 Origin 都帶 :5001 → 放行
    c = app.test_client()
    r = c.post("/auth/logout",
               headers={"Host": "localhost:5001", "Origin": "http://localhost:5001"})
    assert not _is_csrf_block(r)


def test_config_default_trusted_origins_empty():
    assert TestConfig.CSRF_TRUSTED_ORIGINS == ""
