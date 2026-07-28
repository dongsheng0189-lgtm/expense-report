import ipaddress
import json
from datetime import datetime, timezone
from app.extensions import db


def _normalize_ip_or_cidr(s):
    """能 parse 成 IP/CIDR 的正規化為標準字串（同位址不同寫法/空白視為同一個）；
    不合法值回 None，呼叫端沿用原字串（不驗證、不丟棄，維持既有語意）。"""
    try:
        if "/" in s:
            return str(ipaddress.ip_network(s, strict=False))
        return str(ipaddress.ip_address(s))
    except ValueError:
        return None


class Store(db.Model):
    __tablename__ = "stores"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    code = db.Column(db.String(30), unique=True, nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)      # 對外連結 kill-switch：停用→該店裝置擋在計算機外
    viewable = db.Column(db.Boolean, nullable=False, default=True)    # 檢視顯示：不勾→從選店選單/月報表等檢視隱藏（不影響營運）
    allowed_ips = db.Column(db.Text, nullable=True)  # JSON 陣列字串（IP/CIDR）；None/空=未設定
    created_at = db.Column(
        db.DateTime, nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    users = db.relationship("User", back_populates="store")

    def get_allowed_ips(self):
        if not self.allowed_ips:
            return []
        try:
            v = json.loads(self.allowed_ips)
            return [str(x) for x in v] if isinstance(v, list) else []
        except (ValueError, TypeError):
            return []

    def set_allowed_ips(self, ips):
        """trim 後、能 parse 成 IP/CIDR 者正規化再去重（避免同一位址因空白/寫法不同被
        視為不同值）；不合法值原樣保留（不驗證、不丟棄），只用 trim 後字串去重。"""
        seen = set()
        result = []
        for x in ips:
            s = str(x).strip()
            key = _normalize_ip_or_cidr(s)
            if key is None:
                key = s
            if key in seen:
                continue
            seen.add(key)
            result.append(key)
        self.allowed_ips = json.dumps(result)
