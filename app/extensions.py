from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_limiter import Limiter

db = SQLAlchemy()
migrate = Migrate()


def _client_ip_key():
    # 延遲 import 避免與 app.security.edge 的 import cycle；behind CF 用真實 client IP。
    from app.security.edge import get_real_client_ip
    return get_real_client_ip() or "unknown"


limiter = Limiter(key_func=_client_ip_key, default_limits=[], storage_uri="memory://")
