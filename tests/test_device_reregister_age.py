import time
from datetime import datetime, timezone, timedelta

from app.extensions import db
from app.models.device import Device
from app.devices.routes import _cleanup_pending_devices


def test_reregister_does_not_reset_pending_age(app):
    # 待核准裝置重新註冊時，不可把 created_at 重置成現在（否則 10 分逾時規則永遠不生效）。
    with app.app_context():
        db.create_all()
        d = Device(client_uid="pend", is_approved=False)
        d.created_at = datetime.now(timezone.utc) - timedelta(minutes=11)
        db.session.add(d)
        db.session.commit()
    c = app.test_client(); c.set_cookie("device_uid", "pend")
    r = c.post("/api/v1/register-device", json={"client_uid": "pend"})
    assert r.status_code == 200
    with app.app_context():
        # created_at 應仍為 11 分前 → 一般清理（不排除）仍應視為逾時可刪
        assert _cleanup_pending_devices() == 1
