# Phase 2 P2-c Web Push 推播 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 登入鎖定觸發時，背景推播 Web Push 給已訂閱的 super_admin 裝置，即使沒開 app 也能即時收到（app 內告警仍是底層）。

**Architecture:** 在既有 `SecurityEvent` 告警底層上加 opt-in 推播。新 `PushSubscription` 表存 super_admin 的 Web Push 訂閱；`app/push/webpush.py` 用 `pywebpush`（VAPID 自產金鑰）在 module-level `ThreadPoolExecutor` 背景 fire-and-forget 送出；`app/security/lockout.py` 寫完事件後呼叫 `notify_lockout`。前端在資安 pane 加訂閱開關，`sw.js` 加 `push`/`notificationclick` handler。

**Tech Stack:** Flask / SQLAlchemy / alembic、`pywebpush`（VAPID）、既有 PWA `sw.js`、pytest / node --test。

## Global Constraints

- 前端不輪詢；狀態全進 DB（workers>1 不用 module-level dict）。module-level `ThreadPoolExecutor` 屬無狀態工具，允許（比照 `app/images/image_utils.py`）。
- 時間 UI 台灣時間、DB 存 UTC。
- 接收者一律 `super_admin`（`role_required("super_admin")`）。
- **未設 VAPID 金鑰 → 推播自動關閉**：訂閱端點回 feature-off、`notify_lockout` no-op；app 告警不受影響、測試無需真金鑰即全綠。
- 推播送出**絕不可拖慢或中斷登入路徑**（背景 executor + lockout 端 try/except 包住）。
- 依賴操作一律走 uv（venv 無 pip）：`uv pip compile --generate-hashes --strip-extras --output-file=requirements.txt requirements.in`；裝進 venv 用 `uv pip install --python .venv/bin/python ...`。
- 後端測試：`.venv/bin/python -m pytest -q`；前端：`node --test tests/js/*.mjs`。
- 分支 `feat/phase2-security` 續疊，**不 merge**。

---

### Task 1: PushSubscription model + migration

**Files:**
- Create: `app/models/push_subscription.py`
- Modify: `app/models/__init__.py`
- Create: `migrations/versions/<rev>_add_push_subscriptions.py`
- Test: `tests/test_push_subscription_model.py`

**Interfaces:**
- Produces: `PushSubscription(id, user_id, endpoint, p256dh, auth, created_at)`，`endpoint` unique。

- [ ] **Step 1: Write the failing test**

```python
# tests/test_push_subscription_model.py
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models.user import User
from app.models.push_subscription import PushSubscription


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
    yield app


def test_persist_and_unique_endpoint(app):
    with app.app_context():
        u = User(name="老闆", role="super_admin", store_id=None)
        u.set_password("111111")
        db.session.add(u); db.session.commit()
        db.session.add(PushSubscription(
            user_id=u.id, endpoint="https://push/1", p256dh="k", auth="a"))
        db.session.commit()
        assert PushSubscription.query.count() == 1
        # 同 endpoint 再插 → IntegrityError
        db.session.add(PushSubscription(
            user_id=u.id, endpoint="https://push/1", p256dh="k2", auth="a2"))
        with pytest.raises(Exception):
            db.session.commit()
        db.session.rollback()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_push_subscription_model.py -q`
Expected: FAIL（`ModuleNotFoundError: app.models.push_subscription`）

- [ ] **Step 3: Create the model**

```python
# app/models/push_subscription.py
from datetime import datetime, timezone
from app.extensions import db


class PushSubscription(db.Model):
    """super_admin 的 Web Push 訂閱（每裝置一列，以 endpoint 唯一）。"""
    __tablename__ = "push_subscriptions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    endpoint = db.Column(db.Text, nullable=False, unique=True)
    p256dh = db.Column(db.Text, nullable=False)
    auth = db.Column(db.Text, nullable=False)
    created_at = db.Column(
        db.DateTime, nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
```

- [ ] **Step 4: Register in models package**

在 `app/models/__init__.py`：import 區加一行、`__all__` 加 `"PushSubscription"`。

```python
from app.models.push_subscription import PushSubscription
```

```python
__all__ = [
    "Store", "User", "ROLES", "is_valid_pin", "Category", "DocType",
    "Device", "FxRate", "Expense", "Handover", "AuditLog", "OcrLog",
    "AppSetting", "AccountingPeriod", "LoginLock", "SecurityEvent",
    "PushSubscription",
]
```

- [ ] **Step 5: Confirm current alembic head, then write migration**

Run: `FLASK_APP=wsgi.py .venv/bin/python -m flask db heads`
Expected: 印出 `b6801343261e (head)`。若不同，用實際 head 當下方 `down_revision`。

```python
# migrations/versions/c1a2b3d4e5f6_add_push_subscriptions.py
"""add push_subscriptions (P2-c web push)

Revision ID: c1a2b3d4e5f6
Revises: b6801343261e
Create Date: 2026-07-27

"""
from alembic import op
import sqlalchemy as sa

revision = 'c1a2b3d4e5f6'
down_revision = 'b6801343261e'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'push_subscriptions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('endpoint', sa.Text(), nullable=False),
        sa.Column('p256dh', sa.Text(), nullable=False),
        sa.Column('auth', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('endpoint', name='uq_push_subscriptions_endpoint'),
    )
    with op.batch_alter_table('push_subscriptions', schema=None) as batch_op:
        batch_op.create_index('ix_push_subscriptions_user_id', ['user_id'])


def downgrade():
    with op.batch_alter_table('push_subscriptions', schema=None) as batch_op:
        batch_op.drop_index('ix_push_subscriptions_user_id')
    op.drop_table('push_subscriptions')
```

- [ ] **Step 6: Run test to verify it passes + migration applies**

Run: `.venv/bin/python -m pytest tests/test_push_subscription_model.py -q`
Expected: PASS
Run: `FLASK_APP=wsgi.py .venv/bin/python -m flask db upgrade`
Expected: 套用 `c1a2b3d4e5f6`，無錯。

- [ ] **Step 7: Commit**

```bash
git add app/models/push_subscription.py app/models/__init__.py \
  migrations/versions/c1a2b3d4e5f6_add_push_subscriptions.py \
  tests/test_push_subscription_model.py
git commit -m "feat(push): PushSubscription 模型 + migration（P2-c）"
```

---

### Task 2: pywebpush 依賴 + webpush 送出模組 + config

**Files:**
- Modify: `requirements.in`, `requirements.txt`（uv 重鎖）
- Modify: `app/config.py`
- Create: `app/push/__init__.py`（空）
- Create: `app/push/webpush.py`
- Modify: `.env.example`
- Test: `tests/test_webpush_deliver.py`

**Interfaces:**
- Consumes: `PushSubscription`（Task 1）。
- Produces:
  - `app.push.webpush.push_enabled() -> bool`
  - `app.push.webpush.deliver_lockout(title: str, body: str, url: str) -> None`（同步，假設已在 app context 內；送給所有 super_admin 訂閱，404/410 刪列）
  - `app.push.webpush.send_to_super_admins(title, body, url) -> None`（背景 executor 包 app_context 呼叫 `deliver_lockout`）
  - `app.push.webpush.notify_lockout(detail: str) -> None`（未 enabled 則 no-op；否則呼叫 `send_to_super_admins`）
  - config：`VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` / `VAPID_SUBJECT` / `WEBPUSH_TIMEOUT`

- [ ] **Step 1: 加 pywebpush 依賴並用 uv 重鎖**

在 `requirements.in`，於 `psycopg2-binary==2.9.12` 那行後、transitive 註解區之前，加一行（先不釘 patch，讓 uv 決定）：

```
# Web Push 推播（P2-c）：VAPID 簽章 + payload 加密（連帶 requests / cryptography / http-ece / py-vapid）
pywebpush
```

Run（重鎖並讀出 uv 解出的精確版）：
```bash
uv pip compile --generate-hashes --strip-extras --output-file=requirements.txt requirements.in
grep -iE '^pywebpush==' requirements.txt
```
Expected: 印出 `pywebpush==X.Y.Z`。把 `requirements.in` 那行 `pywebpush` 改成該精確版 `pywebpush==X.Y.Z`（比照本專案 .in 直接釘死慣例），再重跑一次 compile：
```bash
uv pip compile --generate-hashes --strip-extras --output-file=requirements.txt requirements.in
```

- [ ] **Step 2: 裝進 venv**

Run:
```bash
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -c "import pywebpush; print('pywebpush ok')"
```
Expected: `pywebpush ok`

- [ ] **Step 3: 加 config（VAPID env）**

在 `app/config.py` 的 `class Config` 內，接在 `CLOUDFLARE_SHARED_SECRET` 之後加：

```python
    # Web Push 推播（P2-c）。金鑰自產一次、走 Zeabur env；未設則推播自動關閉。
    VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")
    VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")
    VAPID_SUBJECT = os.environ.get("VAPID_SUBJECT", "mailto:admin@example.com")
    WEBPUSH_TIMEOUT = int(os.environ.get("WEBPUSH_TIMEOUT", "10"))
```

- [ ] **Step 4: 加 .env.example 說明**

在 `.env.example` 末尾加（含產金鑰指令說明）：

```
# --- Web Push 推播（P2-c，選用）---
# 未設則推播功能自動關閉，app 內資安告警不受影響。
# 產生金鑰（一次）：uv run --no-project --with pywebpush -- vapid --gen
#   會產生 private_key.pem / public_key.pem；再取瀏覽器用的 applicationServerKey：
#   uv run --no-project --with pywebpush -- vapid --applicationServerKey
# 私鑰請保密、勿進 git。
VAPID_PUBLIC_KEY=
VAPID_PRIVATE_KEY=
VAPID_SUBJECT=mailto:you@example.com
```

- [ ] **Step 5: Write the failing test**

```python
# tests/test_webpush_deliver.py
import pytest
from unittest.mock import patch
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models.user import User
from app.models.push_subscription import PushSubscription
from app.push import webpush as wp


@pytest.fixture
def app():
    app = create_app(TestConfig)
    app.config["VAPID_PUBLIC_KEY"] = "pub"
    app.config["VAPID_PRIVATE_KEY"] = "priv"
    app.config["VAPID_SUBJECT"] = "mailto:a@b.c"
    with app.app_context():
        db.create_all()
    yield app


def _seed(app):
    with app.app_context():
        sa = User(name="老闆", role="super_admin", store_id=None); sa.set_password("111111")
        mgr = User(name="店長", role="manager", store_id=None); mgr.set_password("222222")
        db.session.add_all([sa, mgr]); db.session.commit()
        db.session.add_all([
            PushSubscription(user_id=sa.id, endpoint="https://push/sa1", p256dh="k", auth="a"),
            PushSubscription(user_id=sa.id, endpoint="https://push/sa2", p256dh="k", auth="a"),
            PushSubscription(user_id=mgr.id, endpoint="https://push/mgr", p256dh="k", auth="a"),
        ])
        db.session.commit()


def test_deliver_only_super_admin_subs(app):
    _seed(app)
    with app.app_context():
        with patch("app.push.webpush.webpush") as m:
            wp.deliver_lockout("t", "b", "/")
        sent = {c.kwargs["subscription_info"]["endpoint"] for c in m.call_args_list}
        assert sent == {"https://push/sa1", "https://push/sa2"}  # 不含 manager


def test_deliver_deletes_dead_subscription(app):
    from pywebpush import WebPushException
    _seed(app)

    class _Resp:
        status_code = 410

    def _side(*a, **k):
        if k["subscription_info"]["endpoint"] == "https://push/sa1":
            raise WebPushException("gone", response=_Resp())

    with app.app_context():
        with patch("app.push.webpush.webpush", side_effect=_side):
            wp.deliver_lockout("t", "b", "/")
        eps = {s.endpoint for s in PushSubscription.query.all()}
        assert "https://push/sa1" not in eps        # 410 → 已刪
        assert "https://push/sa2" in eps


def test_notify_lockout_noop_when_disabled(app):
    app.config["VAPID_PUBLIC_KEY"] = ""
    app.config["VAPID_PRIVATE_KEY"] = ""
    with app.app_context():
        with patch("app.push.webpush.send_to_super_admins") as m:
            wp.notify_lockout("detail")
        m.assert_not_called()


def test_notify_lockout_sends_when_enabled(app):
    with app.app_context():
        with patch("app.push.webpush.send_to_super_admins") as m:
            wp.notify_lockout("detail")
        m.assert_called_once()
```

- [ ] **Step 6: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_webpush_deliver.py -q`
Expected: FAIL（`app.push` 不存在）

- [ ] **Step 7: Create the push package + module**

```python
# app/push/__init__.py
```

```python
# app/push/webpush.py
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from flask import current_app
from pywebpush import webpush, WebPushException
from app.extensions import db
from app.models.push_subscription import PushSubscription
from app.models.user import User

logger = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=2)


def push_enabled():
    cfg = current_app.config
    return bool(cfg.get("VAPID_PUBLIC_KEY") and cfg.get("VAPID_PRIVATE_KEY")
                and cfg.get("VAPID_SUBJECT"))


def deliver_lockout(title, body, url):
    """同步送出（假設已在 app context 內）。送給所有 super_admin 訂閱；404/410 刪列。
    正式由 send_to_super_admins 在背景 app_context 呼叫；測試直接呼叫。"""
    cfg = current_app.config
    private_key = cfg.get("VAPID_PRIVATE_KEY")
    subject = cfg.get("VAPID_SUBJECT")
    timeout = cfg.get("WEBPUSH_TIMEOUT", 10)
    payload = json.dumps({"title": title, "body": body, "url": url})
    subs = (PushSubscription.query
            .join(User, User.id == PushSubscription.user_id)
            .filter(User.role == "super_admin").all())
    dead = []
    for s in subs:
        try:
            webpush(
                subscription_info={"endpoint": s.endpoint,
                                   "keys": {"p256dh": s.p256dh, "auth": s.auth}},
                data=payload,
                vapid_private_key=private_key,
                vapid_claims={"sub": subject},
                timeout=timeout,
            )
        except WebPushException as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            if code in (404, 410):
                dead.append(s.id)
            else:
                logger.warning("webpush failed (%s): %s", code, e)
        except Exception as e:  # 網路等其他錯誤：略過不中斷
            logger.warning("webpush error: %s", e)
    if dead:
        PushSubscription.query.filter(PushSubscription.id.in_(dead)).delete(
            synchronize_session=False)
        db.session.commit()


def send_to_super_admins(title, body, url):
    """fire-and-forget：背景執行緒開新 app_context 呼叫 deliver_lockout，不擋呼叫端。"""
    app = current_app._get_current_object()

    def _run():
        try:
            with app.app_context():
                deliver_lockout(title, body, url)
        except Exception as e:
            logger.warning("send_to_super_admins failed: %s", e)

    _executor.submit(_run)


def notify_lockout(detail):
    """鎖定觸發推播。未 enabled 則 no-op。detail 目前不外顯（避免揭露多餘細節）。"""
    if not push_enabled():
        return
    send_to_super_admins(
        title="資安警示：登入鎖定",
        body="偵測到連續登入失敗，已鎖定裝置。點開查看資安事件。",
        url="/",
    )
```

- [ ] **Step 8: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_webpush_deliver.py -q`
Expected: PASS（4 passed）

- [ ] **Step 9: Commit**

```bash
git add requirements.in requirements.txt app/config.py app/push/ .env.example \
  tests/test_webpush_deliver.py
git commit -m "feat(push): pywebpush 送出模組 + VAPID config（未設則自動關閉）"
```

---

### Task 3: /admin/push/* 訂閱端點

**Files:**
- Modify: `app/admin/routes.py`
- Test: `tests/test_push_endpoints.py`

**Interfaces:**
- Consumes: `PushSubscription`（Task 1）、`app.push.webpush.push_enabled`（Task 2）、既有 `current_user` / `role_required`。
- Produces:
  - `GET /admin/push/public-key` → `{status:"ok", key}` 或 `{status:"disabled"}`
  - `POST /admin/push/subscribe`（body `{endpoint, keys:{p256dh, auth}}`）→ upsert；未 enabled → 503 `{status:"disabled"}`；缺欄位 → 400
  - `POST /admin/push/unsubscribe`（body `{endpoint}`）→ 刪自己的；回 `{status:"ok"}`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_push_endpoints.py
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models.user import User
from app.models.store import Store
from app.models.device import Device
from app.models.push_subscription import PushSubscription


@pytest.fixture
def app():
    app = create_app(TestConfig)
    app.config["VAPID_PUBLIC_KEY"] = "pub"
    app.config["VAPID_PRIVATE_KEY"] = "priv"
    with app.app_context():
        db.create_all()
        store = Store(name="A店", code="A"); db.session.add(store); db.session.commit()
        sa = User(name="老闆", role="super_admin", store_id=None); sa.set_password("111111")
        mgr = User(name="店長", role="manager", store_id=store.id); mgr.set_password("222222")
        db.session.add_all([sa, mgr]); db.session.commit()
        db.session.add(Device(client_uid="devSA", is_approved=True, bound_user_id=sa.id))
        db.session.add(Device(client_uid="devM", is_approved=True, bound_user_id=mgr.id))
        db.session.commit()
        app._ids = {"sa": sa.id, "mgr": mgr.id}
    yield app


def _login(app, user_id, uid):
    import time
    c = app.test_client()
    c.set_cookie("device_uid", uid)
    with c.session_transaction() as s:
        s["user_id"] = user_id
        s["_last_request_at"] = int(time.time())
    return c


def test_public_key_ok_for_super_admin(app):
    c = _login(app, app._ids["sa"], "devSA")
    r = c.get("/admin/push/public-key")
    assert r.status_code == 200 and r.get_json()["key"] == "pub"


def test_public_key_forbidden_for_manager(app):
    c = _login(app, app._ids["mgr"], "devM")
    assert c.get("/admin/push/public-key").status_code == 403


def test_subscribe_then_upsert(app):
    c = _login(app, app._ids["sa"], "devSA")
    body = {"endpoint": "https://push/x", "keys": {"p256dh": "k1", "auth": "a1"}}
    assert c.post("/admin/push/subscribe", json=body).status_code == 200
    body2 = {"endpoint": "https://push/x", "keys": {"p256dh": "k2", "auth": "a2"}}
    assert c.post("/admin/push/subscribe", json=body2).status_code == 200
    with app.app_context():
        rows = PushSubscription.query.filter_by(endpoint="https://push/x").all()
        assert len(rows) == 1 and rows[0].p256dh == "k2"   # upsert 不新增


def test_subscribe_missing_fields_400(app):
    c = _login(app, app._ids["sa"], "devSA")
    assert c.post("/admin/push/subscribe", json={"endpoint": "x"}).status_code == 400


def test_subscribe_disabled_503(app):
    app.config["VAPID_PUBLIC_KEY"] = ""
    app.config["VAPID_PRIVATE_KEY"] = ""
    c = _login(app, app._ids["sa"], "devSA")
    body = {"endpoint": "https://push/x", "keys": {"p256dh": "k", "auth": "a"}}
    assert c.post("/admin/push/subscribe", json=body).status_code == 503


def test_unsubscribe_deletes_own(app):
    c = _login(app, app._ids["sa"], "devSA")
    body = {"endpoint": "https://push/y", "keys": {"p256dh": "k", "auth": "a"}}
    c.post("/admin/push/subscribe", json=body)
    assert c.post("/admin/push/unsubscribe", json={"endpoint": "https://push/y"}).status_code == 200
    with app.app_context():
        assert PushSubscription.query.filter_by(endpoint="https://push/y").count() == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_push_endpoints.py -q`
Expected: FAIL（404，端點未定義）

- [ ] **Step 3: Add imports to routes.py**

在 `app/admin/routes.py` 頂部：
- 把 `from flask import Blueprint, request, jsonify` 改成 `from flask import Blueprint, request, jsonify, current_app`
- 於既有 model import 區加：
```python
from app.models.push_subscription import PushSubscription
from app.push import webpush as push
```

- [ ] **Step 4: Add the three endpoints**

在 `app/admin/routes.py` 的 `security_ack` 端點之後加：

```python
@admin_bp.get("/push/public-key")
@role_required("super_admin")
def push_public_key():
    if not push.push_enabled():
        return jsonify(status="disabled")
    return jsonify(status="ok", key=current_app.config["VAPID_PUBLIC_KEY"])


@admin_bp.post("/push/subscribe")
@role_required("super_admin")
def push_subscribe():
    if not push.push_enabled():
        return jsonify(status="disabled"), 503
    body = request.get_json(silent=True) or {}
    endpoint = body.get("endpoint")
    keys = body.get("keys") or {}
    p256dh = keys.get("p256dh")
    auth = keys.get("auth")
    if not endpoint or not p256dh or not auth:
        return jsonify(status="error", message="缺少必要欄位"), 400
    me = current_user()
    row = PushSubscription.query.filter_by(endpoint=endpoint).first()
    if row is None:
        row = PushSubscription(endpoint=endpoint)
        db.session.add(row)
    row.user_id = me.id
    row.p256dh = p256dh
    row.auth = auth
    db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/push/unsubscribe")
@role_required("super_admin")
def push_unsubscribe():
    body = request.get_json(silent=True) or {}
    endpoint = body.get("endpoint")
    me = current_user()
    if endpoint:
        PushSubscription.query.filter_by(endpoint=endpoint, user_id=me.id).delete()
        db.session.commit()
    return jsonify(status="ok")
```

- [ ] **Step 5: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_push_endpoints.py -q`
Expected: PASS（6 passed）

- [ ] **Step 6: Commit**

```bash
git add app/admin/routes.py tests/test_push_endpoints.py
git commit -m "feat(push): /admin/push/{public-key,subscribe,unsubscribe} 端點"
```

---

### Task 4: lockout 觸發推播接線

**Files:**
- Modify: `app/security/lockout.py`
- Test: `tests/test_lockout_notifies_push.py`

**Interfaces:**
- Consumes: `app.push.webpush.notify_lockout`（Task 2）。
- 行為：`record_failure` 達鎖定門檻（`just_locked=True`）→ commit 後呼叫 `notify_lockout(detail)`；一般失敗不呼叫；推播錯誤絕不中斷登入路徑。

- [ ] **Step 1: Write the failing test**

```python
# tests/test_lockout_notifies_push.py
import pytest
from unittest.mock import patch
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.security import lockout


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
    yield app


def test_lockout_calls_notify_once(app):
    with app.app_context():
        with patch("app.push.webpush.notify_lockout") as m:
            locked = False
            for _ in range(5):   # 門檻 5 次
                locked = lockout.record_failure("devX|1.1.1.1", detail="pin fail")
            assert locked is True
            m.assert_called_once()


def test_single_failure_does_not_notify(app):
    with app.app_context():
        with patch("app.push.webpush.notify_lockout") as m:
            lockout.record_failure("devY|2.2.2.2", detail="pin fail")
            m.assert_not_called()


def test_notify_error_does_not_break_lockout(app):
    with app.app_context():
        with patch("app.push.webpush.notify_lockout", side_effect=RuntimeError("boom")):
            locked = False
            for _ in range(5):
                locked = lockout.record_failure("devZ|3.3.3.3", detail="pin fail")
            assert locked is True   # 推播爆炸不影響鎖定結果
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_lockout_notifies_push.py -q`
Expected: FAIL（`record_failure` 未呼叫 notify_lockout）

- [ ] **Step 3: Wire notify into record_failure**

在 `app/security/lockout.py` 的 `record_failure`：把結尾

```python
    db.session.commit()
    return just_locked
```

改成：

```python
    db.session.commit()
    if just_locked:
        try:
            from app.push.webpush import notify_lockout
            notify_lockout(detail)
        except Exception:
            logger.warning("notify_lockout failed", exc_info=True)
    return just_locked
```

若 `lockout.py` 尚無 `logger`，於檔案頂部 import 區加：
```python
import logging
logger = logging.getLogger(__name__)
```
（先 `grep -n "^import logging\|getLogger" app/security/lockout.py` 確認是否已有，有則不重複加。）

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_lockout_notifies_push.py -q`
Expected: PASS（3 passed）

- [ ] **Step 5: Full backend suite green**

Run: `.venv/bin/python -m pytest -q`
Expected: 全綠（原 635 + 本階段新測，無 fail）

- [ ] **Step 6: Commit**

```bash
git add app/security/lockout.py tests/test_lockout_notifies_push.py
git commit -m "feat(push): 登入鎖定觸發背景推播（不中斷登入路徑）"
```

---

### Task 5: 前端訂閱邏輯 push_subscribe.js + api.js 方法

**Files:**
- Create: `app/static/js/push_subscribe.js`
- Modify: `app/static/js/admin_api.js`
- Test: `tests/js/push_subscribe.test.mjs`

**Interfaces:**
- Produces:
  - `urlBase64ToUint8Array(base64: string) -> Uint8Array`
  - `getPushState() -> Promise<{supported, permission, subscribed}>`
  - `enablePush(api) -> Promise<{ok, reason?}>`
  - `disablePush(api) -> Promise<{ok}>`
- api.js 新增：`pushPublicKey()`、`pushSubscribe(payload)`、`pushUnsubscribe(payload)`

- [ ] **Step 1: Write the failing test**

```javascript
// tests/js/push_subscribe.test.mjs
import { test } from 'node:test';
import assert from 'node:assert';
import { urlBase64ToUint8Array, getPushState } from '../../app/static/js/push_subscribe.js';

test('urlBase64ToUint8Array 解 base64url + padding', () => {
  // 'AQID' = bytes [1,2,3]
  const out = urlBase64ToUint8Array('AQID');
  assert.deepStrictEqual(Array.from(out), [1, 2, 3]);
});

test('urlBase64ToUint8Array 處理 base64url 字元 (-_ )', () => {
  // base64url '-_' 對應 base64 '+/'
  const out = urlBase64ToUint8Array('-_8');   // -> bytes [251, 255]
  assert.deepStrictEqual(Array.from(out), [251, 255]);
});

test('getPushState 在無 Notification/serviceWorker 環境回 supported:false', async () => {
  const st = await getPushState();
  assert.strictEqual(st.supported, false);
  assert.strictEqual(st.subscribed, false);
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `node --test tests/js/push_subscribe.test.mjs`
Expected: FAIL（模組不存在）

- [ ] **Step 3: Create push_subscribe.js**

```javascript
// app/static/js/push_subscribe.js
// Web Push 訂閱邏輯（P2-c）。純前端；後端端點見 /admin/push/*。

export function urlBase64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
  const raw = atob(base64);
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) out[i] = raw.charCodeAt(i);
  return out;
}

export async function getPushState() {
  const supported = typeof Notification !== 'undefined'
    && typeof navigator !== 'undefined' && 'serviceWorker' in navigator
    && typeof window !== 'undefined' && 'PushManager' in window;
  if (!supported) return { supported: false, permission: 'unsupported', subscribed: false };
  const reg = await navigator.serviceWorker.ready;
  const sub = await reg.pushManager.getSubscription();
  return { supported: true, permission: Notification.permission, subscribed: !!sub };
}

export async function enablePush(api) {
  const { status, data } = await api.pushPublicKey();
  if (status !== 200 || data.status !== 'ok' || !data.key) return { ok: false, reason: 'disabled' };
  const perm = await Notification.requestPermission();
  if (perm !== 'granted') return { ok: false, reason: 'denied' };
  const reg = await navigator.serviceWorker.ready;
  const sub = await reg.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: urlBase64ToUint8Array(data.key),
  });
  const json = sub.toJSON();
  await api.pushSubscribe({ endpoint: json.endpoint, keys: json.keys });
  return { ok: true };
}

export async function disablePush(api) {
  const reg = await navigator.serviceWorker.ready;
  const sub = await reg.pushManager.getSubscription();
  if (sub) {
    await api.pushUnsubscribe({ endpoint: sub.endpoint });
    await sub.unsubscribe();
  }
  return { ok: true };
}
```

- [ ] **Step 4: Add api.js methods**

在 `app/static/js/admin_api.js` 的 `export const api = {` 內，`securityBlockDevice` 那行之後加：

```javascript
  pushPublicKey: () => req('GET', '/admin/push/public-key'),
  pushSubscribe: (payload) => req('POST', '/admin/push/subscribe', payload),
  pushUnsubscribe: (payload) => req('POST', '/admin/push/unsubscribe', payload),
```

- [ ] **Step 5: Run test to verify it passes**

Run: `node --test tests/js/push_subscribe.test.mjs`
Expected: PASS（3 passed）

- [ ] **Step 6: Commit**

```bash
git add app/static/js/push_subscribe.js app/static/js/admin_api.js \
  tests/js/push_subscribe.test.mjs
git commit -m "feat(push): 前端訂閱邏輯 push_subscribe.js + api 方法"
```

---

### Task 6: sw.js push handler + 資安 pane 訂閱開關 + go-live 收斂

**Files:**
- Modify: `app/static/sw.js`
- Modify: `app/static/js/admin_security.js`
- Modify: `docs/ops/prod-go-live-checklist.md`

**Interfaces:**
- Consumes: `push_subscribe.js` 的 `getPushState`/`enablePush`/`disablePush`（Task 5）、`admin_api.js` 的 `api`（Task 5）。
- 無自動化測試（sw.js / UI 屬手動 QA）；本任務結尾跑既有全套確保無回歸。

- [ ] **Step 1: sw.js 加 push / notificationclick handler + bump 版本 + STATIC_URLS**

在 `app/static/sw.js`：
- `const CACHE_NAME = 'calc-v81';` → `const CACHE_NAME = 'calc-v82';`
- `STATIC_URLS` 陣列內，`'/static/js/super_stores_mobile.js',` 之後加一行 `'/static/js/push_subscribe.js',`
- 檔案末尾（最後一個 `addEventListener('fetch', ...)` 之後）加：

```javascript
self.addEventListener('push', (event) => {
  let payload = {};
  try { payload = event.data ? event.data.json() : {}; } catch (e) { payload = {}; }
  const title = payload.title || '資安警示';
  const options = {
    body: payload.body || '',
    data: { url: payload.url || '/' },
    tag: 'security-alert',
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || '/';
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((cs) => {
      for (const c of cs) {
        if ('focus' in c) { c.navigate?.(url); return c.focus(); }
      }
      return self.clients.openWindow(url);
    })
  );
});
```

- [ ] **Step 2: 資安 pane 加推播開關**

在 `app/static/js/admin_security.js`：
- 頂部 import 區加：
```javascript
import { getPushState, enablePush, disablePush } from './push_subscribe.js';
```
- 在 `container.innerHTML = \`...\`;` 的模板字串內，「資安事件」那張 `wk-card` 之後（結尾 `` `; `` 之前）插入推播卡：

```html
    <div class="wk-card" style="margin-top:12px">
      <div class="wk-card-head"><span class="wk-card-title">推播通知</span><span class="wk-spacer"></span>
        <button class="wk-btn wk-btn-secondary wk-btn-sm" id="sec-push-toggle" type="button" disabled>—</button>
      </div>
      <div class="wk-card-body"><span class="wk-muted" id="sec-push-hint">檢查中…</span></div>
    </div>
```

- 在既有事件掛載區（`container.querySelector('#sec-ack')...` 附近）之後、函式結尾 `}` 之前，加推播開關的初始化與事件：

```javascript
  const pushBtn = container.querySelector('#sec-push-toggle');
  const pushHint = container.querySelector('#sec-push-hint');
  async function refreshPush() {
    const st = await getPushState();
    if (!st.supported) {
      pushBtn.textContent = '不支援'; pushBtn.disabled = true;
      pushHint.textContent = '此裝置/瀏覽器不支援推播（iOS 需先「加到主畫面」）。';
      return;
    }
    if (st.permission === 'denied') {
      pushBtn.textContent = '已封鎖'; pushBtn.disabled = true;
      pushHint.textContent = '通知權限已被封鎖，請到瀏覽器設定開啟。';
      return;
    }
    pushBtn.disabled = false;
    pushBtn.textContent = st.subscribed ? '關閉推播' : '開啟推播';
    pushHint.textContent = st.subscribed ? '鎖定事件會推播到此裝置。' : '開啟後鎖定事件會推播到此裝置。';
    pushBtn.dataset.on = st.subscribed ? '1' : '0';
  }
  pushBtn?.addEventListener('click', async () => {
    pushBtn.disabled = true;
    try {
      if (pushBtn.dataset.on === '1') {
        await disablePush(api);
      } else {
        const r = await enablePush(api);
        if (!r.ok) {
          if (r.reason === 'denied') alert('未取得通知權限。');
          else if (r.reason === 'disabled') alert('伺服器尚未設定推播（VAPID）。');
        }
      }
    } catch (e) {
      alert('推播設定失敗。');
    }
    await refreshPush();
  });
  refreshPush();
```

（若 `app.css` 無 `wk-card-body` / `wk-muted`，沿用既有等效呈現即可——用 `wk-empty` 包 hint、卡片內容直接放 `<div class="wk-empty">`。實作時先 `grep -n "wk-card-body\|wk-muted" app/static/css/app.css` 確認；不存在就把上面 `wk-card-body`/`wk-muted` 換成 `wk-empty`。）

- [ ] **Step 3: 收斂進 go-live checklist**

在 `docs/ops/prod-go-live-checklist.md` 加一段 P2-c 項目：

```markdown
## P2-c Web Push 推播
- [ ] 產生 VAPID 金鑰（一次）：`uv run --no-project --with pywebpush -- vapid --gen`；取 applicationServerKey：`... vapid --applicationServerKey`
- [ ] Zeabur 設 `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` / `VAPID_SUBJECT`（私鑰保密、勿進 git）；未設則推播靜默關閉、app 告警照常。
- [ ] 經理 iPhone：Safari 開站 → 分享 → 「加到主畫面」→ 開 app → 資安 pane 開啟推播（iOS 16.4+）。
- [ ] 真機驗證：故意連續登入失敗觸發鎖定 → 經理裝置收到推播 → 點通知開資安 pane。
```

- [ ] **Step 4: 全套回歸 + 前端測試**

Run:
```bash
.venv/bin/python -m pytest -q
node --test tests/js/*.mjs
```
Expected: 後端全綠、前端全綠。

- [ ] **Step 5: Commit**

```bash
git add app/static/sw.js app/static/js/admin_security.js docs/ops/prod-go-live-checklist.md
git commit -m "feat(push): sw.js push handler + 資安 pane 訂閱開關 + go-live 收斂（cache→v82）"
```

---

## 手動 QA（真機，本 plan 後）

- **桌面 Chrome（現在可驗）**：設好本機 VAPID env → 以 super_admin 登入 → 資安 pane「開啟推播」→ 連續 5 次登入失敗觸發鎖定 → 桌面通知彈出 → 點通知聚焦到 app。
- **iOS（等經理 iPhone）**：加主畫面後重跑上述；未加主畫面/未授權 → 應仍能看 app 內告警（退回底層）。
- **關閉推播**：按「關閉推播」→ `PushSubscription` 該列消失、不再收到。

## Self-Review 對照（spec → task）

- §3 pywebpush / VAPID env / 背景送出 / 未設關閉 → Task 2 ✓
- §3 不改 manifest → 全 plan 未動 manifest ✓
- §4 PushSubscription 表 + migration → Task 1 ✓
- §5 push_enabled / send_to_super_admins / notify_lockout / 死訂閱清除 → Task 2 ✓
- §5 三端點 role guard / upsert / feature-off → Task 3 ✓
- §5 lockout 接線 → Task 4 ✓
- §6 push_subscribe.js / 資安 pane 開關 / sw.js handler / CACHE bump → Task 5, 6 ✓
- §7 測試（mock pywebpush、角色守門、lockout 觸發、urlBase64） → Task 1–5 ✓
- §8 go-live 啟用收斂 → Task 6 ✓
