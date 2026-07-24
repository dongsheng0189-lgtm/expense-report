from app.models.store import Store


def test_store_allowed_ips_roundtrip():
    s = Store(name="A", code="A")
    assert s.get_allowed_ips() == []          # None → []
    s.set_allowed_ips(["1.2.3.4", "10.0.0.0/24"])
    assert s.allowed_ips is not None          # 存成 JSON 字串
    assert s.get_allowed_ips() == ["1.2.3.4", "10.0.0.0/24"]


def test_store_allowed_ips_bad_json_returns_empty():
    s = Store(name="A", code="A")
    s.allowed_ips = "not-json"
    assert s.get_allowed_ips() == []
