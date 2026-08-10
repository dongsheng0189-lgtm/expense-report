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
    """changes[].field 由這支函式產生，會被前端 renderTrailRows 原封不動印給使用者看
    （單據歷程的 A→B 明細：「金額 100→250」）。這是面向使用者的文案，不是內部鍵值，
    後端改字或改用英文欄名，畫面就會跟著變且不會有任何錯誤訊息。鎖住「金額」這個標籤。"""
    changes = log_changes({"amount": 100.0, "category_id": None, "note": None},
                           {"amount": 250.0, "category_id": None, "note": None},
                           {})
    assert len(changes) == 1
    assert changes[0]["field"] == "金額"
    assert changes[0]["from"] == 100.0
    assert changes[0]["to"] == 250.0


def test_log_changes_detects_summary_change():
    """log_changes 目前只比對 amount/category_id/note，漏了 summary（Task 3 加的欄位）。
    主管稽核改摘要時 AuditLog 有寫 row，但 log_changes 回空陣列，導致單據歷程/操作記錄
    的 A→B 明細看不到摘要變更——這條測試鎖住修好後的行為。"""
    changes = log_changes({"amount": 100.0, "category_id": None, "note": None, "summary": "舊摘要"},
                           {"amount": 100.0, "category_id": None, "note": None, "summary": "新摘要"},
                           {})
    assert len(changes) == 1
    assert changes[0] == {"field": "摘要", "from": "舊摘要", "to": "新摘要"}


def test_record_check(app):
    _, uid, eid = _mk(app)
    with app.app_context():
        e = db.session.get(Expense, eid)
        record_check(e, uid); db.session.commit()
        row = AuditLog.query.filter_by(action="check").one()
        assert row.before_json is None
        assert row.after_json == {"status": "audited"}
