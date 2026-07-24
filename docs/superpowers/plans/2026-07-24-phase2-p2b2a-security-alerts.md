# Phase 2 P2-b②-A：super_admin 資安告警 pane Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 讓經理（super_admin）在 app 內看到資安事件（未讀紅點）、對目前鎖定中的裝置解鎖或封鎖（撤銷裝置）。

**Architecture:** 純消費 P2-b① 既有 `SecurityEvent`/`LoginLock`（無 schema 變更）。後端在 `admin_bp` 新增 4 支端點（皆 super_admin）；前端新增 `admin_security.js` render 模組，掛進經理手機殼 `super_app.js` 第 8 個 tab + 桌面 `admin.js`，紅點於 app 掛載時一次性取數（不輪詢）。

**Tech Stack:** Flask、SQLAlchemy、pytest（後端）；原生 ES module 前端、node --test（純邏輯）。無新第三方套件。

## Global Constraints
- **不輪詢；狀態全進 DB**：紅點計數不用 `setInterval`，掛載時打一次、切 pane 時再取。
- **時間**：DB 存 UTC；UI 台灣時間用既有 `formatDateTimeTW`（`app/static/js/audit_util.js`）。`locked_until` 取回若 naive 補 `timezone.utc` 再比較（沿用 `app/security/lockout.py:check_locked` 的時區處理）。
- **權限**：本 plan 4 支端點皆 `@role_required("super_admin")`。
- **回傳格式**：業務層 `jsonify(status="ok"/"error", message=...)`。
- **不改 P2-b① 鎖定演算法**；封鎖裝置重用既有 `revoke_device` 的效果（設 `Device.is_revoked=True`）。
- 每個 task 結尾 `.venv/bin/python -m pytest -q` 全綠（基準 586 passed，只增不減）。

## File Structure
| 檔案 | 動作 | 責任 |
|---|---|---|
| `app/admin/routes.py` | Modify | 加 4 支 `/admin/security/*` 端點 + 共用撤銷 helper。 |
| `tests/test_admin_security.py` | Create | 4 端點 + 權限 TDD。 |
| `app/static/js/admin_security.js` | Create | `renderSecurity(container, ctx)`：兩區渲染 + 動作 + 純 helper。 |
| `app/static/js/admin_api.js` | Modify | 加 security 相關 API 方法。 |
| `app/static/js/super_app.js` | Modify | 加 `security` tab + 掛載時取未讀數設徽章。 |
| `app/static/js/admin.js` | Modify | 桌面側邊欄加 security tab（共用 render）。 |
| `tests/js/security_helpers.test.mjs` | Create | 純 helper（parseLockKey / remainingMinutes）node 測試。 |

**Interfaces（供前端/後續）**：
- `GET /admin/security/overview` → `{status, active_locks:[{id,device_uid,ip,locked_until,lock_count,fail_count,device_id}], events:[{id,event_type,detail,created_at,acknowledged}], unack_count}`
- `POST /admin/security/ack` → `{status:"ok", unack_count:0}`
- `POST /admin/security/locks/<id>/unlock` → `{status:"ok"}`（或 404）
- `POST /admin/security/locks/<id>/block-device` → `{status:"ok"}`（或 400 message）

---

## Task 1: overview + ack 端點（事件讀取 + 全部已讀）

**Files:**
- Modify: `app/admin/routes.py`（檔尾加端點；頂部 import 補 `datetime`/model）
- Test: `tests/test_admin_security.py`（Create）

**Interfaces:**
- Consumes: `LoginLock`/`SecurityEvent`（`app/models/`）、`db`、`role_required`、`current_user`。
- Produces: `GET /admin/security/overview`、`POST /admin/security/ack`。

- [ ] **Step 1: 寫失敗測試**

`tests/test_admin_security.py`：
```python
from datetime import datetime, timezone, timedelta
from app.extensions import db
from app.models.user import User
from app.models.store import Store
from app.models.device import Device
from app.models.login_lock import LoginLock
from app.models.security_event import SecurityEvent


def _login_as(app, user_id, uid="devSA"):
    c = app.test_client()
    c.set_cookie("device_uid", uid)
    with c.session_transaction() as s:
        s["user_id"] = user_id
        import time
        s["_last_request_at"] = int(time.time())
    return c


def _base(app):
    with app.app_context():
        db.create_all()
        store = Store(name="A店", code="A")
        db.session.add(store); db.session.commit()
        sa = User(name="老闆", role="super_admin", store_id=None)
        sa.set_password("111111")
        mgr = User(name="店長", role="manager", store_id=store.id)
        mgr.set_password("222222")
        db.session.add_all([sa, mgr]); db.session.commit()
        dev = Device(client_uid="devSA", is_approved=True, bound_user_id=sa.id)
        db.session.add(dev); db.session.commit()
        return {"sa": sa.id, "mgr": mgr.id, "store": store.id}


def _now():
    return datetime.now(timezone.utc)


def test_overview_lists_active_locks_events_and_unack(app):
    ids = _base(app)
    with app.app_context():
        # 一個仍鎖定的 lock、一個已到期的（不該列入 active）
        db.session.add(LoginLock(key="dev1|1.1.1.1", lock_count=1,
                                 locked_until=_now() + timedelta(minutes=20)))
        db.session.add(LoginLock(key="dev2|2.2.2.2", lock_count=1,
                                 locked_until=_now() - timedelta(minutes=5)))
        db.session.add(SecurityEvent(event_type="login_lockout", detail="e1"))
        db.session.commit()
    c = _login_as(app, ids["sa"])
    r = c.get("/admin/security/overview")
    assert r.status_code == 200
    body = r.get_json()
    assert body["status"] == "ok"
    keys = [l["device_uid"] + "|" + l["ip"] for l in body["active_locks"]]
    assert "dev1|1.1.1.1" in keys and "dev2|2.2.2.2" not in keys
    assert body["unack_count"] == 1
    assert len(body["events"]) == 1


def test_overview_forbidden_for_non_super_admin(app):
    ids = _base(app)
    c = _login_as(app, ids["mgr"], uid="devSA")
    r = c.get("/admin/security/overview")
    assert r.status_code == 403


def test_ack_marks_all_unread(app):
    ids = _base(app)
    with app.app_context():
        db.session.add(SecurityEvent(event_type="login_lockout", detail="a"))
        db.session.add(SecurityEvent(event_type="login_lockout", detail="b"))
        db.session.commit()
    c = _login_as(app, ids["sa"])
    r = c.post("/admin/security/ack")
    assert r.status_code == 200
    assert r.get_json()["unack_count"] == 0
    with app.app_context():
        assert SecurityEvent.query.filter(SecurityEvent.acknowledged_at.is_(None)).count() == 0
        one = SecurityEvent.query.first()
        assert one.acknowledged_by == ids["sa"]
```

- [ ] **Step 2: 跑確認 fail**

Run: `.venv/bin/python -m pytest tests/test_admin_security.py -q`
Expected: FAIL（端點 404/未定義）。

- [ ] **Step 3: 加端點**

`app/admin/routes.py` 頂部 import 區補：
```python
from datetime import datetime, timezone
from app.models.login_lock import LoginLock
from app.models.security_event import SecurityEvent
```
檔尾加：
```python
def _aware(dt):
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


@admin_bp.get("/security/overview")
@role_required("super_admin")
def security_overview():
    now = datetime.now(timezone.utc)
    active = []
    rows = LoginLock.query.filter(LoginLock.locked_until.isnot(None)).all()
    for r in rows:
        lu = _aware(r.locked_until)
        if lu is None or lu <= now:
            continue
        uid, _, ip = (r.key or "").partition("|")
        dev = Device.query.filter_by(client_uid=uid).first() if uid and uid != "-" else None
        active.append({
            "id": r.id, "device_uid": uid, "ip": ip,
            "locked_until": lu.isoformat(), "lock_count": r.lock_count,
            "fail_count": r.fail_count, "device_id": dev.id if dev else None,
        })
    active.sort(key=lambda x: x["locked_until"], reverse=True)

    evs = (SecurityEvent.query
           .order_by(SecurityEvent.created_at.desc()).limit(50).all())
    events = [{
        "id": e.id, "event_type": e.event_type, "detail": e.detail,
        "created_at": _aware(e.created_at).isoformat() if e.created_at else None,
        "acknowledged": e.acknowledged_at is not None,
    } for e in evs]
    unack = SecurityEvent.query.filter(SecurityEvent.acknowledged_at.is_(None)).count()
    return jsonify(status="ok", active_locks=active, events=events, unack_count=unack)


@admin_bp.post("/security/ack")
@role_required("super_admin")
def security_ack():
    now = datetime.now(timezone.utc)
    me = current_user()
    SecurityEvent.query.filter(SecurityEvent.acknowledged_at.is_(None)).update(
        {SecurityEvent.acknowledged_at: now, SecurityEvent.acknowledged_by: me.id},
        synchronize_session=False,
    )
    db.session.commit()
    return jsonify(status="ok", unack_count=0)
```

- [ ] **Step 4: 跑確認 pass**

Run: `.venv/bin/python -m pytest tests/test_admin_security.py -q`
Expected: 3 passed。

- [ ] **Step 5: 全測試 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠。
```bash
git add app/admin/routes.py tests/test_admin_security.py
git commit -m "feat(security): /admin/security overview+ack 端點（資安事件讀取/全部已讀）"
```

---

## Task 2: unlock + block-device 端點（鎖定動作）

**Files:**
- Modify: `app/admin/routes.py`（加 2 端點 + 共用撤銷 helper）
- Test: `tests/test_admin_security.py`（append）

**Interfaces:**
- Consumes: `LoginLock`、`Device`、`db`。
- Produces: `POST /admin/security/locks/<id>/unlock`、`POST /admin/security/locks/<id>/block-device`。

- [ ] **Step 1: 寫失敗測試**

`tests/test_admin_security.py` append：
```python
def test_unlock_deletes_lock(app):
    ids = _base(app)
    with app.app_context():
        db.session.add(LoginLock(key="devX|9.9.9.9", lock_count=1,
                                 locked_until=_now() + timedelta(minutes=20)))
        db.session.commit()
        lid = LoginLock.query.filter_by(key="devX|9.9.9.9").first().id
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/security/locks/{lid}/unlock")
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    with app.app_context():
        assert LoginLock.query.get(lid) is None


def test_unlock_404_when_missing(app):
    ids = _base(app)
    c = _login_as(app, ids["sa"])
    r = c.post("/admin/security/locks/99999/unlock")
    assert r.status_code == 404


def test_block_device_revokes(app):
    ids = _base(app)
    with app.app_context():
        d = Device(client_uid="devLost", is_approved=True)
        db.session.add(d); db.session.commit()
        db.session.add(LoginLock(key="devLost|8.8.8.8", lock_count=1,
                                 locked_until=_now() + timedelta(minutes=20)))
        db.session.commit()
        lid = LoginLock.query.filter_by(key="devLost|8.8.8.8").first().id
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/security/locks/{lid}/block-device")
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    with app.app_context():
        assert Device.query.filter_by(client_uid="devLost").first().is_revoked is True


def test_block_device_400_when_no_device(app):
    ids = _base(app)
    with app.app_context():
        db.session.add(LoginLock(key="-|7.7.7.7", lock_count=1,
                                 locked_until=_now() + timedelta(minutes=20)))
        db.session.commit()
        lid = LoginLock.query.filter_by(key="-|7.7.7.7").first().id
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/security/locks/{lid}/block-device")
    assert r.status_code == 400
    assert "裝置" in r.get_json()["message"]
```

- [ ] **Step 2: 跑確認 fail**

Run: `.venv/bin/python -m pytest tests/test_admin_security.py -k "unlock or block" -q`
Expected: FAIL（端點未定義）。

- [ ] **Step 3: 加端點 + 共用 helper**

`app/admin/routes.py` 檔尾加：
```python
def _revoke_device_row(device):
    """撤銷裝置（與 revoke_device 端點同效果：擋掉 is_device_authorized）。"""
    device.is_revoked = True


@admin_bp.post("/security/locks/<int:lock_id>/unlock")
@role_required("super_admin")
def security_unlock(lock_id):
    row = db.session.get(LoginLock, lock_id)
    if row is None:
        return jsonify(status="error", message="lock not found"), 404
    db.session.delete(row)
    db.session.commit()
    return jsonify(status="ok")


@admin_bp.post("/security/locks/<int:lock_id>/block-device")
@role_required("super_admin")
def security_block_device(lock_id):
    row = db.session.get(LoginLock, lock_id)
    if row is None:
        return jsonify(status="error", message="lock not found"), 404
    uid, _, _ip = (row.key or "").partition("|")
    if not uid or uid == "-":
        return jsonify(status="error", message="此鎖定無對應裝置（可能為 seed 期或無裝置 cookie）"), 400
    dev = Device.query.filter_by(client_uid=uid).first()
    if dev is None:
        return jsonify(status="error", message="此鎖定無對應裝置（查無此裝置）"), 400
    _revoke_device_row(dev)
    db.session.commit()
    return jsonify(status="ok")
```

> **不順帶解鎖 lock**（spec 決策）：封鎖只撤裝置；鎖定列留待自然到期或另按解鎖。
> 既有 `revoke_device` 端點可日後改用 `_revoke_device_row(device)`，本 task 不動它（避免擴大範圍）。

- [ ] **Step 4: 跑確認 pass**

Run: `.venv/bin/python -m pytest tests/test_admin_security.py -q`
Expected: 7 passed（含 Task 1 的 3 個）。

- [ ] **Step 5: 全測試 + commit**

Run: `.venv/bin/python -m pytest -q` → 全綠。
```bash
git add app/admin/routes.py tests/test_admin_security.py
git commit -m "feat(security): /admin/security 解鎖 + 封鎖裝置端點"
```

---

## Task 3: 前端資安 pane + 掛載紅點

**Files:**
- Create: `app/static/js/admin_security.js`
- Modify: `app/static/js/admin_api.js`、`app/static/js/super_app.js`、`app/static/js/admin.js`
- Test: `tests/js/security_helpers.test.mjs`（Create）

**Interfaces:**
- Consumes: 上述 4 端點。
- Produces: `renderSecurity(container, ctx)`（`ctx.onCountChange(n)` 更新徽章）。

- [ ] **Step 1: 純 helper 失敗測試**

`tests/js/security_helpers.test.mjs`：
```javascript
import test from 'node:test';
import assert from 'node:assert';
import { parseLockKey, remainingMinutes } from '../../app/static/js/security_helpers.mjs';

test('parseLockKey splits uid and ip', () => {
  assert.deepStrictEqual(parseLockKey('devABC12345|203.0.113.7'),
    { uid: 'devABC12345', ip: '203.0.113.7' });
  assert.deepStrictEqual(parseLockKey('-|1.2.3.4'), { uid: '-', ip: '1.2.3.4' });
});

test('remainingMinutes rounds up from now', () => {
  const future = new Date(Date.now() + 20 * 60 * 1000).toISOString();
  const m = remainingMinutes(future, Date.now());
  assert.ok(m >= 19 && m <= 20);
  assert.strictEqual(remainingMinutes(new Date(Date.now() - 1000).toISOString(), Date.now()), 0);
});
```

- [ ] **Step 2: 跑確認 fail**

Run: `node --test tests/js/security_helpers.test.mjs`
Expected: FAIL（模組不存在）。

- [ ] **Step 3: 寫純 helper 模組**

`app/static/js/security_helpers.mjs`（可被 node 測試與瀏覽器共用；瀏覽器端由 `admin_security.js` import）：
```javascript
export function parseLockKey(key) {
  const i = (key || '').indexOf('|');
  if (i < 0) return { uid: key || '', ip: '' };
  return { uid: key.slice(0, i), ip: key.slice(i + 1) };
}

export function remainingMinutes(lockedUntilIso, nowMs) {
  const diff = new Date(lockedUntilIso).getTime() - nowMs;
  return diff <= 0 ? 0 : Math.ceil(diff / 60000);
}
```

- [ ] **Step 4: 跑確認 pass**

Run: `node --test tests/js/security_helpers.test.mjs`
Expected: 2 tests pass。

- [ ] **Step 5: admin_api.js 加方法**

`app/static/js/admin_api.js` 的 api 物件內加（放 device 相關方法附近）：
```javascript
  securityOverview: () => req('GET', '/admin/security/overview'),
  securityAck: () => req('POST', '/admin/security/ack'),
  securityUnlock: (id) => req('POST', `/admin/security/locks/${id}/unlock`),
  securityBlockDevice: (id) => req('POST', `/admin/security/locks/${id}/block-device`),
```

- [ ] **Step 6: 寫 `admin_security.js`**

`app/static/js/admin_security.js`：
```javascript
import { api } from './admin_api.js';
import { formatDateTimeTW } from './audit_util.js';
import { escapeHtml } from './admin_util.js';
import { parseLockKey, remainingMinutes } from './security_helpers.mjs';

export async function renderSecurity(container, ctx = {}) {
  container.innerHTML = '<div class="wk-muted" style="padding:12px">載入中…</div>';
  let data;
  try {
    const { status, data: d } = await api.securityOverview();
    if (status !== 200 || d.status !== 'ok') throw new Error();
    data = d;
  } catch (_e) {
    container.innerHTML = '<div class="wk-muted" style="padding:12px">載入失敗</div>';
    return;
  }
  if (ctx.onCountChange) ctx.onCountChange(data.unack_count || 0);

  const now = Date.now();
  const lockRows = (data.active_locks || []).map((l) => {
    const { uid } = parseLockKey(`${l.device_uid}|${l.ip}`);
    const mins = remainingMinutes(l.locked_until, now);
    const canBlock = l.device_id != null;
    return `
      <div class="wk-card" data-lock="${l.id}" data-can-block="${canBlock}">
        <div>裝置 ${escapeHtml(uid).slice(0, 10)}… · IP ${escapeHtml(l.ip)}</div>
        <div class="wk-muted">鎖到 ${formatDateTimeTW(l.locked_until)}（剩 ${mins} 分 · 第 ${l.lock_count} 次）</div>
        <div class="wk-rowbtns">
          <button class="wk-btn wk-btn-secondary" data-act="unlock" type="button">解鎖</button>
          <button class="wk-btn wk-btn-danger-soft" data-act="block" type="button" ${canBlock ? '' : 'disabled'}>封鎖裝置</button>
        </div>
      </div>`;
  }).join('') || '<div class="wk-muted">目前沒有鎖定中的裝置</div>';

  const evRows = (data.events || []).map((e) => `
      <div class="wk-log-row">
        <span class="mb-dot ${e.acknowledged ? '' : 'mb-dot-bad'}"></span>
        <span>${formatDateTimeTW(e.created_at)}</span>
        <span>${escapeHtml(e.detail || '')}</span>
      </div>`).join('') || '<div class="wk-muted">尚無資安事件</div>';

  container.innerHTML = `
    <div class="wk-section-title">目前鎖定中</div>
    <div id="sec-locks">${lockRows}</div>
    <div class="wk-section-title" style="margin-top:16px">資安事件
      <button class="wk-btn wk-btn-secondary" id="sec-ack" type="button" style="float:right">全部標為已讀</button>
    </div>
    <div id="sec-events">${evRows}</div>`;

  container.querySelector('#sec-ack')?.addEventListener('click', async () => {
    await api.securityAck();
    if (ctx.onCountChange) ctx.onCountChange(0);
    renderSecurity(container, ctx);
  });
  container.querySelectorAll('[data-lock]').forEach((card) => {
    const id = card.dataset.lock;
    card.querySelector('[data-act="unlock"]').addEventListener('click', async () => {
      if (!confirm('確定解鎖？該裝置將可立即再登入。')) return;
      await api.securityUnlock(id);
      renderSecurity(container, ctx);
    });
    const blockBtn = card.querySelector('[data-act="block"]');
    if (blockBtn && !blockBtn.disabled) {
      blockBtn.addEventListener('click', async () => {
        if (!confirm('確定封鎖此裝置？該機需重新綁定核准才能再用。')) return;
        const { data } = await api.securityBlockDevice(id);
        if (data && data.status !== 'ok' && data.message) alert(data.message);
        renderSecurity(container, ctx);
      });
    }
  });
}
```
> CSS class（`wk-card`/`wk-section-title`/`wk-log-row`/`mb-dot`/`wk-btn-*`/`wk-muted`）沿用既有；若 `wk-section-title` 不存在，改用既有標題 class（實作時 grep `app/static/css/app.css` 對齊，勿新造樣式系統）。

- [ ] **Step 7: 掛進手機殼 `super_app.js`**

`app/static/js/super_app.js`：
1. 頂部 import：`import { renderSecurity } from './admin_security.js';`
2. `TABS` 陣列加 `'security'`（放 `'logs'` 之後、`'mypw'` 之前）；`LABELS` 加 `security: '資安'`。
3. `renderPane(name)` 的 dispatch 加分支：
   ```javascript
   } else if (name === 'security') {
     el.innerHTML = '<div class="mb-pane-title" style="padding:12px 14px 0">資安</div><div class="mb-admin-embed"></div>';
     renderSecurity(el.querySelector('.mb-admin-embed'), { onCountChange: setSecurityBadge });
   ```
4. DOM：確保有 `<section class="mb-pane" id="mb-pane-security">`（比照其他 pane 的建立方式；若 pane 是動態生成則沿用該機制）。tab 列的 `security` tab 上放徽章 `<span class="mb-badge zero" id="mb-security-badge">0</span>`（比照 employee_app.js 的 `mb-confirm-badge`）。
5. 加 `setSecurityBadge(n)`（比照 `setConfirmBadge`）：
   ```javascript
   function setSecurityBadge(n) {
     const b = document.getElementById('mb-security-badge');
     if (!b) return;
     b.textContent = String(n);
     b.classList.toggle('zero', !n);
   }
   ```
6. **掛載時取未讀數**（不輪詢）：在既有掛載流程（`refreshStores().then(() => renderPane(state.tab))` 附近）加一次性：
   ```javascript
   api.securityOverview().then(({ data }) => {
     if (data && typeof data.unack_count === 'number') setSecurityBadge(data.unack_count);
   }).catch(() => {});
   ```

- [ ] **Step 8: 桌面 `admin.js` 加 tab**

`app/static/js/admin.js`：於 super_admin 側邊欄 tab 清單加「資安」，render 分支呼叫 `renderSecurity(paneEl, {})`（桌面不強制徽章，可省 onCountChange 或同法接一個桌面徽章元素）。比照該檔既有 tab 註冊方式（grep `showAdminPanel` 的 tab 定義處對齊）。

- [ ] **Step 9: 全前後端測試 + 手動 QA + commit**

Run: `node --test tests/js/*.mjs` → 全綠；`.venv/bin/python -m pytest -q` → 全綠。
> 手動 QA（DevTools 裝置模擬 pointer:coarse）：以 super_admin 登入 → 資安 tab → 有鎖定中卡片可解鎖/封鎖、事件列表未讀有紅點、全部已讀後徽章歸零。
```bash
git add app/static/js/admin_security.js app/static/js/security_helpers.mjs app/static/js/admin_api.js app/static/js/super_app.js app/static/js/admin.js tests/js/security_helpers.test.mjs
git commit -m "feat(security): 前端資安 pane（解鎖/封鎖/已讀）+ 掛載未讀紅點"
```

---

## Self-Review（對照 spec §功能 A）
- A.1 落點：Task 3 手機殼 tab + 桌面 admin.js ✔。
- A1 目前鎖定中（解鎖/封鎖裝置）：Task 2 端點 + Task 3 卡片 ✔。
- A2 資安事件（一鍵已讀）：Task 1 ack + Task 3 事件列 ✔。
- A.2 紅點不輪詢（掛載取數）：Task 3 Step 7.6 ✔。
- A.3 端點四支 + block-device key→device 對映與 400 ✔（Task 1/2）。
- A.4 無 schema 變更 ✔。
- **Placeholder scan**：桌面 admin.js tab 註冊與 super_app.js pane DOM 生成方式標注「比照既有、grep 對齊」——屬既有模式對齊（非空白），實作者需讀該檔現狀；CSS class 同理。
- **Type consistency**：`renderSecurity(container, ctx)`、`ctx.onCountChange`、`parseLockKey`/`remainingMinutes` 跨 Task 3 一致；API 方法名 `securityOverview/Ack/Unlock/BlockDevice` 前後一致。
