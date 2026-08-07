from datetime import datetime, timezone
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Expense, AuditLog
from app.audit.log import snapshot, log_edit_if_changed, record_check, log_changes


def _mk(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        u = User(name="u", role="employee", store_id=s.id); u.set_password("1234")
        db.session.add(u); db.session.commit()
        e = Expense(store_id=s.id, created_by=u.id, status="draft",
                    created_at=datetime.now(timezone.utc), amount=Decimal("100"))
        db.session.add(e); db.session.commit()
        return s.id, u.id, e.id


def test_log_edit_only_when_changed(app):
    _, uid, eid = _mk(app)
    with app.app_context():
        e = db.session.get(Expense, eid)
        before = snapshot(e)
        # 無變動 → 不寫
        assert log_edit_if_changed(e, uid, before) is False
        # 改金額 → 寫一筆 edit，before/after 正確
        from decimal import Decimal
        e.amount = Decimal("250")
        assert log_edit_if_changed(e, uid, before) is True
        db.session.commit()
        rows = AuditLog.query.filter_by(action="edit").all()
        assert len(rows) == 1
        assert rows[0].before_json == {"amount": 100.0, "category_id": None, "note": None}
        assert rows[0].after_json == {"amount": 250.0, "category_id": None, "note": None}


def test_log_changes_amount_field_label_is_locked():
    """前端 audit_util.js 的 fmtVal 靠字串字面比對 field === '金額' 來決定要不要套金額遮罩
    （操作記錄顯示 A→B 時，金額要遮、分類/備註不遮）。這條字串完全由這支函式產生，
    後端若日後改字或新增別的金額類標籤，前端會靜默不遮罩、直接把真金額印在操作記錄上——
    正是遮罩功能要防的事，而且不會有任何錯誤訊息。鎖住這裡，字串一改測試就會炸。"""
    changes = log_changes({"amount": 100.0, "category_id": None, "note": None},
                           {"amount": 250.0, "category_id": None, "note": None},
                           {})
    assert len(changes) == 1
    assert changes[0]["field"] == "金額"
    assert changes[0]["from"] == 100.0
    assert changes[0]["to"] == 250.0


def test_record_check(app):
    _, uid, eid = _mk(app)
    with app.app_context():
        e = db.session.get(Expense, eid)
        record_check(e, uid); db.session.commit()
        row = AuditLog.query.filter_by(action="check").one()
        assert row.before_json is None
        assert row.after_json == {"status": "audited"}
