from datetime import datetime, timezone
from werkzeug.security import generate_password_hash, check_password_hash
from app.extensions import db

ROLES = ("employee", "manager", "accountant", "super_admin")


def is_valid_pin(pw):
    """密碼一律 6 位純數字 PIN。僅供路由入口驗證，model 本身不驗。"""
    return isinstance(pw, str) and len(pw) == 6 and pw.isdigit()


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(
        db.Integer, db.ForeignKey("stores.id"), nullable=True
    )
    name = db.Column(db.String(100), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="employee")
    password_hash = db.Column(db.String(255), nullable=True)
    face_encoding = db.Column(db.LargeBinary, nullable=True)  # 128-d float64 bytes；不存影像
    totp_secret_enc = db.Column(db.Text, nullable=True)   # Fernet 密文；只會計用；明碼永不入庫
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(
        db.DateTime, nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    deleted_at = db.Column(db.DateTime, nullable=True)  # 非 None = 已軟刪除（已離職）

    store = db.relationship("Store", back_populates="users")

    ADMIN_ROLES = ("super_admin",)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        if not self.password_hash:
            return False
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self):
        return self.role in self.ADMIN_ROLES


def display_name(user):
    """歷史記錄顯示用姓名；已軟刪除者標「（已離職）」。"""
    if user is None:
        return ""
    return f"{user.name}（已離職）" if user.deleted_at is not None else user.name
