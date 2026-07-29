import time
from datetime import datetime, timezone

from app.extensions import db
from app.models import Expense, Store, User, Device, OcrLog
import app.storage.r2 as r2mod


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A店", code="A"); db.session.add(s); db.session.commit()
        u = User(name="員工A", role="employee", store_id=s.id); u.set_password("0000")
        dev = Device(client_uid="devEmp", store_id=s.id, is_approved=True)
        db.session.add_all([u, dev]); db.session.commit()
        return s.id, u.id


def _client(app, user_id):
    c = app.test_client(); c.set_cookie("device_uid", "devEmp")
    with c.session_transaction() as sess:
        sess["user_id"] = user_id; sess["_last_request_at"] = int(time.time())
    return c


def test_discard_draft_removes_expense_and_ocr_log_children(app):
    # 丟棄 draft 單時，須一併清掉子表 ocr_log；否則 Postgres 強制 FK 會擋刪 expense（500 丟棄失敗）。
    r2mod._mock_singleton = None
    sid, uid = _seed(app)
    with app.app_context():
        e = Expense(store_id=sid, created_by=uid, status="draft",
                    created_at=datetime.now(timezone.utc))
        db.session.add(e); db.session.commit()
        eid = e.id
        db.session.add(OcrLog(expense_id=eid, store_id=sid, attempt=1,
                              outcome="success", ts=datetime.now(timezone.utc)))
        db.session.commit()
    c = _client(app, uid)
    r = c.delete(f"/expenses/{eid}")
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    with app.app_context():
        assert db.session.get(Expense, eid) is None
        assert OcrLog.query.filter_by(expense_id=eid).count() == 0  # 子列不留孤兒
