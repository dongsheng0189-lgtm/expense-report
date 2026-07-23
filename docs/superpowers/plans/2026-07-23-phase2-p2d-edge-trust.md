# Phase 2 P2-d：邊緣信任 + 真實 IP + 安全 header Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立「原站只信任來自 Cloudflare 的流量 + 正確取得真實 client IP + 基本安全 header」的地基，供後續 P2-a 地點閘用真實 IP、並讓外人無法直連/查到原站。

**Architecture:** 新增 `app/security/edge.py`：`get_real_client_ip()`（只在確認經過 Cloudflare 時採信 `CF-Connecting-IP`，否則用 `remote_addr`）、`is_from_cloudflare()`（驗 Cloudflare Transform Rule 加的共享密鑰 header）、`register_edge(app)`（`before_request` 擋非 CF 直連 + `after_request` 加安全 header）。在 `create_app` 於 `register_gates` **之前**註冊（CF-only 要最先跑）。純後端，正統 TDD（Flask test client + 假 header）。**不動**既有 gates/路由/前端。Cloudflare 後台設定寫成部署步驟（Task 5），非程式碼。

**Tech Stack:** Flask、pytest（既有測試框架）。無新增第三方套件（不引入 flask-talisman，自寫 after_request 較可控）。

## Global Constraints

- **不改後端任務流/既有 gates/前端**；只新增 `app/security/` 模組 + 在 `create_app` 註冊 + `config.py` 加設定。
- **dev/local 不得被擋**：未設 `CLOUDFLARE_SHARED_SECRET`（空值）時，CF-only 閘**停用**（放行），本機開發/既有測試照常。
- **`/health` 必須豁免 CF-only 閘**：Zeabur 健康檢查**直連原站、不經 CF**，被擋會導致部署判定不健康。
- **真實 IP 只信 CF**：只有 `is_from_cloudflare()` 為真時才採信 `CF-Connecting-IP`；**絕不**直接信 `X-Forwarded-For` 最左值（可偽造）。
- **CSP 先 Report-Only**（不阻擋），待 img-src(R2 影像網域)/style 調校驗證後，另案改 enforcing——本 plan 不冒險用會擋死 PWA 的 enforcing CSP。
- **HSTS 只在 `HSTS_ENABLED=true`（prod）送**，避免本機 https dev 被 HSTS 釘住。
- 每個 task 結尾 `.venv/bin/python -m pytest -q` 全綠（基準：本分支目前 567 passed；本 plan 只加測試，數字只增不減）；前端未動不需跑 node（但別誤改前端）。

## File Structure

| 檔案 | 動作 | 責任 |
|---|---|---|
| `app/security/__init__.py` | **Create** | 空 package 標記。 |
| `app/security/edge.py` | **Create** | `is_from_cloudflare(req)`、`get_real_client_ip(req)`、`register_edge(app)`（CF-only before_request + 安全 header after_request）。 |
| `app/config.py` | Modify（append 設定） | `CLOUDFLARE_SHARED_SECRET`、`CLOUDFLARE_ORIGIN_VERIFY_HEADER`、`HSTS_ENABLED`。 |
| `app/__init__.py` | Modify（1 處） | `create_app` 於 `register_gates` 之前 `register_edge(app)`。 |
| `tests/test_security_edge.py` | **Create** | 真實 IP、CF-only 閘（含 /health 豁免、未設密鑰停用）、安全 header 三組測試。 |

**Interfaces（供後續 P2-a / P2-b 用）**：
- `get_real_client_ip(req=None) -> str`：地點閘（P2-a）與登入鎖定（P2-b）都用它取「真實 client IP」。
- `is_from_cloudflare(req=None) -> bool`。

---

## Task 1: 真實 client IP + Cloudflare 信任判斷（`edge.py` 核心 + config）

**Files:**
- Create: `app/security/__init__.py`（空）
- Create: `app/security/edge.py`（先只 `is_from_cloudflare` + `get_real_client_ip`）
- Modify: `app/config.py`（append 三個設定）
- Create: `tests/test_security_edge.py`（本 task 先寫這兩個函式的測試）

**Interfaces:**
- Produces: `is_from_cloudflare(req=None) -> bool`、`get_real_client_ip(req=None) -> str`。

- [ ] **Step 1: 寫失敗測試（真實 IP + CF 判斷）**

`tests/test_security_edge.py`：
```python
import pytest
from app import create_app


class _Cfg:
    TESTING = True
    APP_ENV = "test"
    SECRET_KEY = "test-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    CLOUDFLARE_SHARED_SECRET = "cf-secret-xyz"
    CLOUDFLARE_ORIGIN_VERIFY_HEADER = "X-Origin-Verify"
    HSTS_ENABLED = False


@pytest.fixture
def app():
    return create_app(_Cfg)


def test_is_from_cloudflare_true_when_secret_matches(app):
    from app.security.edge import is_from_cloudflare
    with app.test_request_context(headers={"X-Origin-Verify": "cf-secret-xyz"}):
        assert is_from_cloudflare() is True


def test_is_from_cloudflare_false_when_header_missing_or_wrong(app):
    from app.security.edge import is_from_cloudflare
    with app.test_request_context(headers={"X-Origin-Verify": "wrong"}):
        assert is_from_cloudflare() is False
    with app.test_request_context():
        assert is_from_cloudflare() is False


def test_real_ip_uses_cf_connecting_ip_only_when_cloudflare(app):
    from app.security.edge import get_real_client_ip
    # 經 CF：採信 CF-Connecting-IP
    with app.test_request_context(
        headers={"X-Origin-Verify": "cf-secret-xyz", "CF-Connecting-IP": "203.0.113.9"},
        environ_base={"REMOTE_ADDR": "10.0.0.1"},
    ):
        assert get_real_client_ip() == "203.0.113.9"
    # 未經 CF：忽略 CF-Connecting-IP（可能偽造），用 remote_addr
    with app.test_request_context(
        headers={"CF-Connecting-IP": "203.0.113.9"},
        environ_base={"REMOTE_ADDR": "10.0.0.1"},
    ):
        assert get_real_client_ip() == "10.0.0.1"


def test_real_ip_falls_back_to_remote_addr_when_secret_unset():
    from app.security.edge import get_real_client_ip

    class _NoCF(_Cfg):
        CLOUDFLARE_SHARED_SECRET = ""

    app = create_app(_NoCF)
    with app.test_request_context(
        headers={"X-Origin-Verify": "anything", "CF-Connecting-IP": "203.0.113.9"},
        environ_base={"REMOTE_ADDR": "10.0.0.1"},
    ):
        assert get_real_client_ip() == "10.0.0.1"
```

- [ ] **Step 2: 跑測試確認 fail**

Run: `.venv/bin/python -m pytest tests/test_security_edge.py -q`
Expected: FAIL（`ModuleNotFoundError: app.security.edge` 或函式未定義）

- [ ] **Step 3: 加 config**

`app/config.py` 的 `Config` 類別內 append：
```python
    # Cloudflare 邊緣信任：Transform Rule 在「CF→原站」加的共享密鑰 header 值。
    # 空值＝未部署在 CF 後（dev/local）→ CF-only 閘停用、真實 IP 退回 remote_addr。
    CLOUDFLARE_SHARED_SECRET = os.environ.get("CLOUDFLARE_SHARED_SECRET", "")
    CLOUDFLARE_ORIGIN_VERIFY_HEADER = os.environ.get("CLOUDFLARE_ORIGIN_VERIFY_HEADER", "X-Origin-Verify")
    # HSTS 只在 prod 開（避免本機 https 被釘）。
    HSTS_ENABLED = os.environ.get("HSTS_ENABLED", "false").lower() == "true"
```
> `app/config.py` 頂部已 `import os`（現有設定就用 `os.environ`）；若無則補 `import os`。

- [ ] **Step 4: 寫 `edge.py` 兩個函式**

Create `app/security/__init__.py`（空檔）。
Create `app/security/edge.py`：
```python
from flask import request, current_app


def _cf_secret():
    return current_app.config.get("CLOUDFLARE_SHARED_SECRET") or ""


def is_from_cloudflare(req=None):
    """僅在請求帶有 Cloudflare Transform Rule 加的共享密鑰 header 且相符時為真。
    未設密鑰（dev/local）一律回 False。"""
    req = req or request
    secret = _cf_secret()
    if not secret:
        return False
    header = current_app.config.get("CLOUDFLARE_ORIGIN_VERIFY_HEADER", "X-Origin-Verify")
    return req.headers.get(header) == secret


def get_real_client_ip(req=None):
    """真實 client IP：只有確認經過 Cloudflare 時才採信 CF-Connecting-IP，
    否則用 remote_addr（絕不信任可偽造的 X-Forwarded-For 最左值）。"""
    req = req or request
    if is_from_cloudflare(req):
        cf_ip = (req.headers.get("CF-Connecting-IP") or "").strip()
        if cf_ip:
            return cf_ip
    return req.remote_addr
```

- [ ] **Step 5: 跑測試確認 pass**

Run: `.venv/bin/python -m pytest tests/test_security_edge.py -q`
Expected: PASS（4 個測試綠）

- [ ] **Step 6: 全測試 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠（既有 567 + 新 4）
```bash
git add app/security/__init__.py app/security/edge.py app/config.py tests/test_security_edge.py
git commit -m "feat(security): 真實 client IP + Cloudflare 信任判斷（只信 CF-Connecting-IP）"
```

---

## Task 2: CF-only 原站閘（擋非 Cloudflare 直連，/health 豁免）

在 `edge.py` 加 `register_edge(app)` 的 `before_request`：設了密鑰（部署在 CF 後）時，非 CF 直連的請求一律 403（藏原站）；`/health` 豁免（Zeabur 直連健康檢查）；未設密鑰時停用。

**Files:**
- Modify: `app/security/edge.py`（加 `register_edge` + CF-only before_request）
- Modify: `app/__init__.py`（`create_app` 於 `register_gates` 前呼叫 `register_edge(app)`）
- Modify: `tests/test_security_edge.py`（append CF-only 閘測試）

**Interfaces:**
- Consumes: `is_from_cloudflare`（Task 1）。
- Produces: `register_edge(app)`。

- [ ] **Step 1: 寫失敗測試（CF-only 閘）**

`tests/test_security_edge.py` append：
```python
def test_direct_origin_blocked_when_secret_set(app):
    c = app.test_client()
    # 非豁免路徑（/）無 CF 密鑰 header 直連 → CF-only 閘最先跑 → 403（早於路由/裝置閘）
    r = c.get("/", headers={})
    assert r.status_code == 403
    assert r.get_json()["status"] == "forbidden_origin"


def test_cloudflare_request_passes_gate(app):
    c = app.test_client()
    r = c.get("/health", headers={"X-Origin-Verify": "cf-secret-xyz"})
    assert r.status_code == 200  # /health 本就回 200


def test_health_exempt_from_cf_gate(app):
    c = app.test_client()
    # /health 直連（無 CF header）仍放行（Zeabur 健康檢查）
    r = c.get("/health", headers={})
    assert r.status_code == 200


def test_gate_disabled_when_secret_unset():
    class _NoCF(_Cfg):
        CLOUDFLARE_SHARED_SECRET = ""

    app = create_app(_NoCF)
    c = app.test_client()
    r = c.get("/health", headers={})   # 未設密鑰 → 閘停用
    assert r.status_code == 200
```
> `/` 路由存在（`create_app` 未直接定義 `/`，但 `web_bp` 提供首頁）；若 `/` 在測試環境因 DB/seed 無法回應，改用 `/health` 以外任一經閘路徑，或斷言「403 早於路由邏輯」。實作時以 `/health`（豁免，200）與非豁免路徑（403）對比即可，重點是閘行為，不是該路由本身。

- [ ] **Step 2: 跑測試確認 fail**

Run: `.venv/bin/python -m pytest tests/test_security_edge.py -k "gate or direct or health or cloudflare_request" -q`
Expected: FAIL（`register_edge` 未定義 / 閘未生效）

- [ ] **Step 3: 加 `register_edge` 的 CF-only 閘**

`app/security/edge.py` append：
```python
from flask import jsonify

# Zeabur 健康檢查直連原站、不經 CF，必須豁免。
_CF_ONLY_EXEMPT_PATHS = ("/health",)


def register_edge(app):
    @app.before_request
    def _cloudflare_only():
        # 只在有設共享密鑰（= 部署在 CF 後）時強制；dev/local 未設則放行。
        if not _cf_secret():
            return None
        from flask import request as _rq
        if (_rq.path or "") in _CF_ONLY_EXEMPT_PATHS:
            return None
        if not is_from_cloudflare():
            return jsonify(status="forbidden_origin"), 403
        return None
```

- [ ] **Step 4: 在 `create_app` 註冊（register_gates 之前）**

`app/__init__.py`：在 `register_gates(app)` **之前**插入：
```python
    from app.security.edge import register_edge
    register_edge(app)
```
> 位置：`register_edge` 的 before_request 要**最先跑**（比裝置閘早），故註冊順序在 `register_gates` 前。找到現有：
> ```python
>     from app.auth.gates import register_gates
>     register_gates(app)
> ```
> 在這兩行**之前**加上述兩行。

- [ ] **Step 5: 跑測試確認 pass**

Run: `.venv/bin/python -m pytest tests/test_security_edge.py -q`
Expected: PASS

- [ ] **Step 6: 全測試 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠
> ⚠️ 既有測試預設 `CLOUDFLARE_SHARED_SECRET=""`（測試 config 多數不設）→ CF-only 閘停用 → 既有 567 不受影響。若有既有測試設了密鑰而壞，該測試需補 CF header（不預期發生）。
```bash
git add app/security/edge.py app/__init__.py tests/test_security_edge.py
git commit -m "feat(security): CF-only 原站閘（擋非 Cloudflare 直連，/health 豁免）"
```

---

## Task 3: 安全 header（after_request）+ CSP Report-Only

在 `register_edge` 加 `after_request`：所有回應加 `X-Content-Type-Options`/`Referrer-Policy`/`X-Frame-Options`；`HSTS_ENABLED` 時加 HSTS；CSP 先用 **Report-Only**（不阻擋，待 img-src(R2)/style 調校後另案 enforcing）。

**Files:**
- Modify: `app/security/edge.py`（`register_edge` 加 after_request）
- Modify: `tests/test_security_edge.py`（append header 測試）

- [ ] **Step 1: 寫失敗測試（安全 header）**

`tests/test_security_edge.py` append：
```python
def test_security_headers_present(app):
    c = app.test_client()
    r = c.get("/health", headers={"X-Origin-Verify": "cf-secret-xyz"})
    assert r.headers.get("X-Content-Type-Options") == "nosniff"
    assert r.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert r.headers.get("X-Frame-Options") == "DENY"
    assert "frame-ancestors 'none'" in r.headers.get("Content-Security-Policy-Report-Only", "")
    # HSTS_ENABLED=False → 不送 HSTS
    assert r.headers.get("Strict-Transport-Security") is None


def test_hsts_present_when_enabled():
    class _Hsts(_Cfg):
        HSTS_ENABLED = True

    app = create_app(_Hsts)
    c = app.test_client()
    r = c.get("/health", headers={"X-Origin-Verify": "cf-secret-xyz"})
    assert "max-age=" in r.headers.get("Strict-Transport-Security", "")
```

- [ ] **Step 2: 跑測試確認 fail**

Run: `.venv/bin/python -m pytest tests/test_security_edge.py -k "headers or hsts" -q`
Expected: FAIL

- [ ] **Step 3: 加 after_request 安全 header**

`app/security/edge.py` 的 `register_edge(app)` 內 append（與 `_cloudflare_only` 同層）：
```python
    @app.after_request
    def _security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("X-Frame-Options", "DENY")  # 舊瀏覽器；新版靠 CSP frame-ancestors
        if app.config.get("HSTS_ENABLED"):
            resp.headers.setdefault(
                "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
            )
        # CSP 先 Report-Only：不阻擋，只回報。img-src 先放寬（data/blob 供相機/縮圖）。
        # ⚠️ 改成 enforcing 前，另案確認：R2 縮圖若走跨網域 <img src>，img-src 要加該網域；
        #    否則縮圖會被擋。style 'unsafe-inline' 因現有大量 inline style="" 需保留。
        resp.headers.setdefault(
            "Content-Security-Policy-Report-Only",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'"
        )
        return resp
```

- [ ] **Step 4: 跑測試確認 pass**

Run: `.venv/bin/python -m pytest tests/test_security_edge.py -q`
Expected: PASS（全部 8 測試綠）

- [ ] **Step 5: 全測試 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠
```bash
git add app/security/edge.py tests/test_security_edge.py
git commit -m "feat(security): 安全 header（nosniff/referrer/frame）+ HSTS + CSP Report-Only"
```

---

## Task 4: 本機煙霧驗證（不破壞既有行為）

確認加了邊緣層後，本機（未設 CF 密鑰）app 完全照舊。

- [ ] **Step 1: 起 server 煙霧測**

未設 `CLOUDFLARE_SHARED_SECRET`（本機預設空）起 server：
```
cd ~/project/report; set -a; . ./.env 2>/dev/null; set +a; export E2E_LOGIN_BYPASS=1 FLASK_APP=wsgi.py SECRET_KEY=${SECRET_KEY:-dev}; .venv/bin/python -m flask run --port 5001 --no-reload
```
- `curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:5001/health` → `200`（CF-only 閘停用）
- `curl -sI http://127.0.0.1:5001/health` → 有 `X-Content-Type-Options: nosniff`、`Content-Security-Policy-Report-Only`、**無** `Strict-Transport-Security`（HSTS_ENABLED 預設 false）
- 瀏覽器（裝置模擬）開 `/dev/login-super` / `/dev/login-test` → 各角色照舊可登入、可操作（CSP Report-Only 不阻擋；若 console 出現 CSP 違規**只是回報、不擋**，記下來供日後 enforcing 調 img-src/style）。
> 記下 console 的 CSP 違規清單（尤其縮圖 img 來源、任何被擋的資源）——這是未來把 CSP 改 enforcing 的輸入。

- [ ] **Step 2: 停 server**

---

## Task 5: 部署步驟文件（Cloudflare 後台，非程式碼）

把「Cloudflare 端要做什麼」寫成清單，供使用者取得專屬網域後執行。**本 task 只寫文件**（append 到本 plan 或 spec），不動程式。

- [ ] **Step 1: 寫 Cloudflare 設定清單**

在本 plan 末尾（或 `docs/superpowers/` 另建 deploy note）記：
1. 專屬網域 DNS 掛 Cloudflare、指向 Zeabur 原站、開啟 proxied（橘雲）→ 藏原站。
2. SSL/TLS 模式 **Full (strict)**。
3. **Transform Rule（Modify Request Header）**：對送往原站的請求加 `X-Origin-Verify: <一組長隨機密鑰>`。
4. Zeabur 環境變數設 `CLOUDFLARE_SHARED_SECRET=<同一組密鑰>`、`HSTS_ENABLED=true`、`APP_ENV=production`、`SESSION_COOKIE_SECURE=true`。
5. Zeabur 端若能限制「只收 Cloudflare IP 段」更佳（雙保險；否則靠 `X-Origin-Verify`）。
6. 驗證：直連 Zeabur 原站網址（非經網域）→ 應 403 `forbidden_origin`（`/health` 除外）；經網域 → 正常。
7. （選）Cloudflare WAF 基本規則 + 對 `/auth/*` 設邊緣 rate-limit（P2-b 外層）。

- [ ] **Step 2: commit 文件**
```bash
git add docs/superpowers/plans/2026-07-23-phase2-p2d-edge-trust.md
git commit -m "docs(security): P2-d Cloudflare 部署設定清單"
```

---

## Self-Review（對照 spec §L0 + §4）

**Spec coverage**：真實 IP 只信 CF（Task1）✔ / 藏原站·擋非 CF 直連·/health 豁免（Task2）✔ / HSTS·CSP·安全 header（Task3，CSP 先 Report-Only 保守）✔ / dev 不被擋（未設密鑰停用，各 task 測試涵蓋）✔ / Cloudflare 後台設定（Task5 文件）✔ / 供 P2-a/P2-b 用的 `get_real_client_ip`（Task1 產出）✔。

**Placeholder scan**：無 TBD；每步有完整程式碼/指令/預期。**待確認（非 placeholder）**：CSP 改 enforcing 前要收 Task4 的違規清單調 img-src(R2)/style——**刻意延後**（本 plan 只上 Report-Only，零風險）。

**Type consistency**：`is_from_cloudflare(req=None)->bool`、`get_real_client_ip(req=None)->str`、`register_edge(app)` 跨 task 一致；`register_edge` 在 `register_gates` 前註冊（Task2 Step4 明確）。

## 風險 / 注意
- **CF-only 閘的 rollout 要小心**：密鑰要「Cloudflare Transform Rule 加 header」與「Zeabur env `CLOUDFLARE_SHARED_SECRET`」**同時到位**，否則所有請求 403。先在 staging/單機驗證。`/health` 豁免確保 Zeabur 健康檢查不被擋。
- **CSP**：本 plan 只上 Report-Only（不阻擋）。改 enforcing 是後續另案，需先解決 R2 縮圖跨網域 img-src 與 inline style。
- **既有測試**：多數測試不設 `CLOUDFLARE_SHARED_SECRET` → 邊緣閘停用 → 不受影響；安全 header 加在所有回應但既有測試不檢查 header 不存在，故安全。
- **順序相依**：本 plan 是 P2-a 地點閘的前置（P2-a 用 `get_real_client_ip`）。
