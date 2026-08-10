from app.extensions import db


class AuditLog(db.Model):
    __tablename__ = "audit_log"

    id = db.Column(db.Integer, primary_key=True)
    expense_id = db.Column(db.Integer, db.ForeignKey("expenses.id"), nullable=False, index=True)
    actor_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    action = db.Column(db.String(16), nullable=False)  # edit | check
    # 寫入這筆 log 當下 actor 的角色（employee/manager/accountant/super_admin）。
    # 單據歷程用它判斷要不要匿名（會計的動作一律不顯示姓名）。
    # nullable：本欄位之前的既有 log 無從得知當時角色，一律 NULL，判斷端要能吃 NULL。
    # ⚠️ 記錄「當下」角色不違反「不看建立者角色」的鐵律——理由見 app/audit/log.py 的 _actor_role()。
    actor_role = db.Column(db.String(16), nullable=True)
    before_json = db.Column(db.JSON, nullable=True)
    after_json = db.Column(db.JSON, nullable=True)
    ts = db.Column(db.DateTime(timezone=True), nullable=False)
