# P2-b③ CSRF Origin 檢查 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新增一個純後端 `before_request` 守門，對 unsafe 方法（POST/PUT/PATCH/DELETE）比對瀏覽器 `Origin` 標頭，擋跨站請求偽造（CSRF）。

**Architecture:** 於 `app/auth/gates.py` 的 `register_gates()` 內新增 `_csrf_gate`，**註冊在最前**（最外層、最便宜的檢查，偽造請求在碰任何 gate/route 前先擋）。判定：safe 方法放行；無 Origin 放行（交給 SameSite=Lax 兜底）；Origin 的 host ∈ `{request.host} ∪ CSRF_TRUSTED_ORIGINS` 放行；否則 403 `{"status": "csrf_failed"}`。零前端改動、永遠開啟、無 config flag。

**Tech Stack:** Python / Flask、`urllib.parse.urlsplit`、pytest。

**Spec:** `docs/superpowers/specs/2026-07-27-phase2-p2b3-csrf-origin-check-design.md`

## Global Constraints

- 分支 `feat/phase2-security`，續疊、不 merge。
- 回覆與 commit 訊息用繁體中文。
- 只比對 host（含 port，取 `urlsplit(origin).netloc`），**不比 scheme**。
- fail-open：無 Origin 一律放行（測試 client / 非瀏覽器 / Zeabur 健康檢查皆不送 Origin）。
- 全站無「以 GET 改狀態」端點，safe 方法（GET/HEAD/OPTIONS）一律放行。
- 完成後回歸：既有 pytest 628 + node 73 需保持全綠（測試 client 不送 Origin → 全放行，不受影響）。

---

### Task 1: CSRF Origin 守門

**Files:**
- Modify: `app/config.py`（`Config` 類尾端加 `CSRF_TRUSTED_ORIGINS`）
- Modify: `app/auth/gates.py`（import、模組常數/輔助函式、`register_gates` 內新增最前的 `_csrf_gate`）
- Test: `tests/test_csrf_gate.py`（新建）

**Interfaces:**
- Consumes: `create_app(TestConfig)`、`app.test_client()`、既有端點 `POST /auth/logout`（回 `{"status":"ok"}` 200）與 `GET /health`（200）。
- Produces: 新 config `CSRF_TRUSTED_ORIGINS`（str，逗號分隔 host）；新 before_request `_csrf_gate`（回 `None` 放行或 `(jsonify(status="csrf_failed"), 403)`）。

- [ ] **Step 1: 寫失敗測試**

新建 `tests/test_csrf_gate.py`：

```python
import pytest
from app import create_app
from app.config import TestConfig


class _TrustCfg(TestConfig):
    CSRF_TRUSTED_ORIGINS = "expense.example.com"


@pytest.fixture
def app():
    return create_app(TestConfig)


@pytest.fixture
def trust_app():
    return create_app(_TrustCfg)


def _is_csrf_block(r):
    return r.status_code == 403 and (r.get_json() or {}).get("status") == "csrf_failed"


def test_safe_method_with_cross_site_origin_allowed(app):
    # GET 是 safe 方法：帶跨站 Origin 也不擋
    c = app.test_client()
    r = c.get("/health", headers={"Origin": "https://evil.example"})
    assert not _is_csrf_block(r)


def test_post_without_origin_allowed(app):
    # 無 Origin：交給 SameSite=Lax 兜底，放行
    c = app.test_client()
    r = c.post("/auth/logout")
    assert not _is_csrf_block(r)


def test_post_same_host_origin_allowed(app):
    # Origin host == request.host（測試 client 預設 localhost）→ 放行
    c = app.test_client()
    r = c.post("/auth/logout", headers={"Origin": "http://localhost"})
    assert not _is_csrf_block(r)


def test_post_cross_site_origin_blocked(app):
    # 跨站 Origin → 403 csrf_failed
    c = app.test_client()
    r = c.post("/auth/logout", headers={"Origin": "https://evil.example"})
    assert _is_csrf_block(r)


def test_post_trusted_origin_allowed(trust_app):
    # Origin ∈ CSRF_TRUSTED_ORIGINS → 放行（即使 != request.host）
    c = trust_app.test_client()
    r = c.post("/auth/logout", headers={"Origin": "https://expense.example.com"})
    assert not _is_csrf_block(r)


def test_post_origin_with_port_matches_host(app):
    # host 含 port 的比對：Host 與 Origin 都帶 :5001 → 放行
    c = app.test_client()
    r = c.post("/auth/logout",
               headers={"Host": "localhost:5001", "Origin": "http://localhost:5001"})
    assert not _is_csrf_block(r)


def test_config_default_trusted_origins_empty():
    assert TestConfig.CSRF_TRUSTED_ORIGINS == ""
```

- [ ] **Step 2: 跑測試確認失敗**

Run: `.venv/bin/python -m pytest tests/test_csrf_gate.py -q`
Expected: FAIL — `test_post_cross_site_origin_blocked` 不會擋（目前無 gate，logout 回 200），且 `test_config_default_trusted_origins_empty` 報 `AttributeError`（`CSRF_TRUSTED_ORIGINS` 尚未定義）。

- [ ] **Step 3: 加 config**

在 `app/config.py` 的 `class Config` 尾端（`LOCATION_GATE_ENABLED` 那行之後）加：

```python
    # CSRF Origin 檢查：除 request.host 外額外信任的 origin host 清單（逗號分隔，預設空）。
    # prod 若 CF/Zeabur 改寫 Host 或未來多網域，填公開網域即可，免改碼重部署。
    CSRF_TRUSTED_ORIGINS = os.environ.get("CSRF_TRUSTED_ORIGINS", "")
```

- [ ] **Step 4: 加 `_csrf_gate`**

在 `app/auth/gates.py`：

(a) 頂部 import 區加：

```python
from urllib.parse import urlsplit
```

(b) 模組層（`IDLE_MAX_SECONDS = 30 * 60` 之後）加常數與輔助：

```python
_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def _trusted_origin_hosts():
    raw = current_app.config.get("CSRF_TRUSTED_ORIGINS", "") or ""
    return {h.strip() for h in raw.split(",") if h.strip()}
```

(c) 在 `register_gates(app)` 內、`_device_gate` **之前**（成為第一個註冊的 before_request）加：

```python
    @app.before_request
    def _csrf_gate():
        # CSRF：對 unsafe 方法比對 Origin。最外層、最便宜的檢查，偽造請求先擋。
        if request.method in _SAFE_METHODS:
            return None
        origin = request.headers.get("Origin")
        if not origin:
            return None  # 無 Origin：交給 SameSite=Lax 兜底（測試/非瀏覽器/健康檢查）
        origin_host = urlsplit(origin).netloc
        if origin_host in ({request.host} | _trusted_origin_hosts()):
            return None
        return jsonify(status="csrf_failed"), 403
```

- [ ] **Step 5: 跑測試確認通過**

Run: `.venv/bin/python -m pytest tests/test_csrf_gate.py -q`
Expected: PASS（7 passed）

- [ ] **Step 6: 全套回歸**

Run: `.venv/bin/python -m pytest -q`
Expected: PASS，較先前 628 增加 7 → **635 passed**（測試 client 不送 Origin，既有測試不受影響）。

- [ ] **Step 7: Commit**

```bash
git add app/config.py app/auth/gates.py tests/test_csrf_gate.py
git commit -m "feat(security): CSRF Origin 檢查（before_request 比對 Origin host，跨站 POST→403）"
```

---

## Self-Review

**Spec coverage：**
- 機制／判定流程（safe→放行、無 Origin→放行、host∈{request.host}∪trusted→放行、否則 403 csrf_failed）→ Task1 Step4 ✅
- 以方法為準非路徑、不重用 `_EXEMPT`、無路徑豁免 → `_csrf_gate` 僅看 `request.method`，無路徑判斷 ✅
- 只比 host 含 port 不比 scheme → `urlsplit(origin).netloc` + `request.host` ✅
- 永遠開啟無 flag → gate 無 config 開關 ✅
- `CSRF_TRUSTED_ORIGINS` config → Task1 Step3 ✅
- 測試 1–7 → 全數對應 Task1 Step1 的 7 個測試 ✅
- 回歸 628 全綠 → Step6 ✅

**Placeholder scan：** 無 TBD/TODO；所有步驟含實際碼與指令。

**Type consistency：** `_csrf_gate` 回傳 `None` | `(jsonify(...), 403)`；`_trusted_origin_hosts()` 回 `set[str]`；`CSRF_TRUSTED_ORIGINS` 為 str。前後一致。
