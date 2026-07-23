from datetime import datetime, timezone
from app.extensions import db


class SecurityEvent(db.Model):
    """資安事件（如登入鎖定觸發）。供 super_admin app 內告警 / 推播消費。"""
    __tablename__ = "security_events"

    id = db.Column(db.Integer, primary_key=True)
    event_type = db.Column(db.String(50), nullable=False, index=True)  # 'login_lockout' ...
    detail = db.Column(db.Text, nullable=True)                          # 人可讀摘要（含 key/ip 提示）
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )
    acknowledged_at = db.Column(db.DateTime, nullable=True)
    acknowledged_by = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
