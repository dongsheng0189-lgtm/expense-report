from datetime import datetime, timezone
from app.extensions import db


class LoginLock(db.Model):
    """每個「裝置+IP」key 一列，記錄失敗次數與鎖定狀態。"""
    __tablename__ = "login_locks"

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(200), unique=True, nullable=False, index=True)
    fail_count = db.Column(db.Integer, nullable=False, default=0)
    window_start = db.Column(db.DateTime, nullable=True)      # 目前失敗窗起點
    locked_until = db.Column(db.DateTime, nullable=True)       # 鎖到何時（UTC）
    lock_count = db.Column(db.Integer, nullable=False, default=0)  # 退避層級
    updated_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
