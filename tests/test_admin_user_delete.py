from datetime import datetime, timezone
from app.extensions import db
from app.models.user import User, display_name
from app.models.store import Store
from app.models.device import Device


def test_display_name_marks_deleted():
    u = User(name="小明", role="employee")
    assert display_name(u) == "小明"
    u.deleted_at = datetime.now(timezone.utc)
    assert display_name(u) == "小明（已離職）"
