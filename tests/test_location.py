from app.models.store import Store


def test_store_allowed_ips_roundtrip():
    s = Store(name="A", code="A")
    assert s.get_allowed_ips() == []          # None → []
    s.set_allowed_ips(["1.2.3.4", "10.0.0.0/24"])
    assert s.allowed_ips is not None          # 存成 JSON 字串
    assert s.get_allowed_ips() == ["1.2.3.4", "10.0.0.0/24"]


def test_store_allowed_ips_dedup_normalizes_whitespace():
    s = Store(name="A", code="A")
    s.set_allowed_ips(["192.168.1.0/24", " 192.168.1.0/24 "])
    assert s.get_allowed_ips() == ["192.168.1.0/24"]


def test_store_allowed_ips_bad_json_returns_empty():
    s = Store(name="A", code="A")
    s.allowed_ips = "not-json"
    assert s.get_allowed_ips() == []


def test_ip_allowed_exact_and_cidr():
    from app.security.location import ip_allowed
    assert ip_allowed("1.2.3.4", ["1.2.3.4"]) is True
    assert ip_allowed("1.2.3.5", ["1.2.3.4"]) is False
    assert ip_allowed("10.0.0.7", ["10.0.0.0/24"]) is True
    assert ip_allowed("10.0.1.7", ["10.0.0.0/24"]) is False
    assert ip_allowed("1.2.3.4", []) is False          # 空清單 fail-closed
    assert ip_allowed("", ["1.2.3.4"]) is False         # 壞 IP
    assert ip_allowed("not-ip", ["1.2.3.4"]) is False


def test_location_ok_for_roles(app):
    from app.security.location import location_ok_for
    from app.extensions import db
    from app.models.user import User
    from app.models.store import Store
    with app.app_context():
        db.create_all()
        st = Store(name="A", code="A"); db.session.add(st); db.session.flush()
        st.set_allowed_ips(["1.2.3.4"]); db.session.commit()
        emp = User(name="e", role="employee", store_id=st.id)
        acc = User(name="a", role="accountant", store_id=None)
        db.session.add_all([emp, acc]); db.session.commit()
        assert location_ok_for(acc, "9.9.9.9") is True          # 豁免
        assert location_ok_for(emp, "1.2.3.4") is True           # 本店 IP
        assert location_ok_for(emp, "9.9.9.9") is False          # 非本店
        empless = User(name="x", role="employee", store_id=None)
        assert location_ok_for(empless, "1.2.3.4") is False      # 無 store
