# 裝置核准彈窗 + 角色選會計/經理免綁店別 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 裝置核准表單改成彈出視窗；建帳號/改角色時角色為會計(accountant)或經理(super_admin)即自動不綁店別（store_id=null），員工/主管則需綁店。後端把關 + 前端 UI。

**Architecture:** 後端 `app/admin/routes.py` 的 `create_user`/`set_user_role` 加「角色↔店別」不變式（TDD）。前端 `admin_accounts.js` 建帳號表單與列表依角色顯示/隱藏店別；`admin_devices.js` 核准表單改 modal 並套同規則。主管權限維持現狀不動。

**Tech Stack:** Flask/pytest 後端；前端 ES module；`node --test tests/js/*.mjs`；PWA `app/static/sw.js`。

## Global Constraints

- 角色↔店別不變式：`role ∈ {accountant, super_admin}` → `store_id = null`；`role ∈ {employee, manager}` → 需有 store_id。
- **主管（manager）行為維持現狀不動**：只能建當店員工、不能改角色（`create_user` 既有 manager 分支、`set_user_role` 的 `@role_required("super_admin")` 不改）。
- 動 `app/static/*` 必同 commit bump `app/static/sw.js` CACHE_NAME：Task 2 `calc-v98`→`calc-v99`；Task 3 `calc-v99`→`calc-v100`。Task 1 為純後端不 bump。
- 沿用既有 `.wk-modal-backdrop`/`.wk-modal`/`.wk-modal-head`/`.wk-modal-title`/`.wk-modal-x`/`.wk-modal-body`/`.wk-modal-foot` 樣式類別（`wk_modal.js` 同款）。

---

### Task 1: 後端角色↔店別不變式（create_user + set_user_role, TDD）

**Files:**
- Modify: `app/admin/routes.py`（`create_user`、`set_user_role`）
- Test: `tests/test_admin_role_store_binding.py`（新檔）

**Interfaces:**
- `POST /admin/users`（create_user）：role accountant/super_admin → 建立後 store_id 為 null（忽略傳入店）；employee/manager 缺 store → 400 `store required`。
- `POST /admin/users/<id>/role`（set_user_role）：改成 accountant/super_admin → 同時清 store_id=null。

- [ ] **Step 1: 寫失敗測試**

建 `tests/test_admin_role_store_binding.py`：

```python
from app.extensions import db
from app.models.user import User
from app.models.store import Store
from app.models.device import Device


def _login_as(app, user_id):
    c = app.test_client()
    c.set_cookie("device_uid", "devA")
    with c.session_transaction() as s:
        s["user_id"] = user_id
        import time; s["_last_request_at"] = int(time.time())
    return c


def _base(app):
    with app.app_context():
        db.create_all()
        a = Store(name="A店", code="A"); db.session.add(a); db.session.commit()
        sa = User(name="業主", role="super_admin"); sa.set_password("111111")
        db.session.add(sa)
        db.session.add(Device(client_uid="devA", store_id=a.id, is_approved=True))
        db.session.commit()
        return {"a": a.id, "sa": sa.id}


def test_create_accountant_has_no_store_even_if_provided(app):
    ids = _base(app)
    c = _login_as(app, ids["sa"])
    r = c.post("/admin/users", json={"name": "會計", "password": "123456",
                                     "role": "accountant", "store_id": ids["a"]})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        u = User.query.filter_by(name="會計").one()
        assert u.role == "accountant" and u.store_id is None


def test_create_super_admin_has_no_store(app):
    ids = _base(app)
    c = _login_as(app, ids["sa"])
    r = c.post("/admin/users", json={"name": "經理二", "password": "123456",
                                     "role": "super_admin", "store_id": ids["a"]})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        assert User.query.filter_by(name="經理二").one().store_id is None


def test_create_employee_without_store_400(app):
    ids = _base(app)
    c = _login_as(app, ids["sa"])
    r = c.post("/admin/users", json={"name": "員工", "password": "123456", "role": "employee"})
    assert r.status_code == 400
    assert r.get_json()["message"] == "store required"


def test_set_role_to_accountant_clears_store(app):
    ids = _base(app)
    with app.app_context():
        emp = User(name="小明", role="employee", store_id=ids["a"]); emp.set_password("123456")
        db.session.add(emp); db.session.commit()
        emp_id = emp.id
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/users/{emp_id}/role", json={"role": "accountant"})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        u = db.session.get(User, emp_id)
        assert u.role == "accountant" and u.store_id is None
```

- [ ] **Step 2: 跑測試確認 fail**

Run: `.venv/bin/python -m pytest tests/test_admin_role_store_binding.py -q`
Expected: FAIL（現況 create 會保留傳入 store、set_role 不清店、缺 store 不擋）。

- [ ] **Step 3: create_user 加不變式**

`app/admin/routes.py` `create_user` 內，把既有 store 正規化區塊與 manager 檢查（現況約 132–142 行）：

```python
    # normalize store_id to int when present
    if store_id is not None:
        try:
            store_id = int(store_id)
        except (TypeError, ValueError):
            return jsonify(status="error", message="invalid store_id"), 400
        if db.session.get(Store, store_id) is None:
            return jsonify(status="error", message="store not found"), 400
    if actor.role == "manager":
        if role != "employee" or store_id != actor.store_id:
            return jsonify(status="error", message="forbidden"), 403
```

改為（在 manager 檢查前插入角色↔店別不變式）：

```python
    # normalize store_id to int when present
    if store_id is not None:
        try:
            store_id = int(store_id)
        except (TypeError, ValueError):
            return jsonify(status="error", message="invalid store_id"), 400
        if db.session.get(Store, store_id) is None:
            return jsonify(status="error", message="store not found"), 400
    # 角色↔店別不變式：會計/經理不綁店（強制 null）；員工/主管需有店。
    if role in ("accountant", "super_admin"):
        store_id = None
    elif store_id is None:
        return jsonify(status="error", message="store required"), 400
    if actor.role == "manager":
        if role != "employee" or store_id != actor.store_id:
            return jsonify(status="error", message="forbidden"), 403
```

- [ ] **Step 4: set_user_role 改角色時清店**

`app/admin/routes.py` `set_user_role` 內，把（現況約 286–288 行）：

```python
    target.role = role
    db.session.commit()
    return jsonify(status="ok")
```

改為：

```python
    target.role = role
    if role in ("accountant", "super_admin"):
        target.store_id = None   # 會計/經理不綁店
    db.session.commit()
    return jsonify(status="ok")
```

- [ ] **Step 5: 跑測試確認 pass + 全套不回歸**

Run: `.venv/bin/python -m pytest tests/test_admin_role_store_binding.py -q`
Expected: 4 passed。

Run: `.venv/bin/python -m pytest tests/test_admin_store_account.py tests/test_admin_lists.py tests/test_create_user_face.py tests/test_admin_user_delete.py -q`
Expected: 全綠（既有 admin 使用者相關測試不回歸）。

- [ ] **Step 6: Commit**

```bash
git add app/admin/routes.py tests/test_admin_role_store_binding.py
git commit -m "feat(admin): 會計/經理帳號強制不綁店、員工/主管需綁店（create_user + set_user_role）"
```

---

### Task 2: 前端建帳號/改角色依角色顯示店別（admin_accounts.js）

**Files:**
- Modify: `app/static/js/admin_accounts.js`（`renderCreateForm`、`createUser`、`storeCell`）
- Modify: `app/static/sw.js:10`（`calc-v98`→`calc-v99`）

**Interfaces:**
- Consumes: Task 1 後端不變式（會計/經理免店）。
- Produces: 建帳號表單角色改變即顯示/隱藏店別；列表對會計/經理顯示店別「無」。
- 註：DOM 呈現，無新增 node 測試（比照慣例）；手動 QA + review。

- [ ] **Step 1: renderCreateForm 加角色→店別 toggle**

`admin_accounts.js` `renderCreateForm`，在既有 wiring（現況約 226–229 行 `createEl.querySelector('#acc-cap')...`、`#acc-add`...）之後，加：

```js
    const roleEl = createEl.querySelector('#acc-role');
    const storeEl = createEl.querySelector('#acc-store');
    if (isSuper && roleEl && storeEl) {
      const syncStore = () => {
        const noStore = roleEl.value === 'accountant' || roleEl.value === 'super_admin';
        storeEl.style.display = noStore ? 'none' : '';
      };
      roleEl.addEventListener('change', syncStore); syncStore();
    }
```

- [ ] **Step 2: createUser 依角色決定是否帶店**

`admin_accounts.js` `createUser`，把既有 isSuper 分支（現況約 242–249 行）：

```js
    if (isSuper) {
      const storeEl = container.querySelector('#acc-store');
      if (!storeEl || !storeEl.value) { setMsg('請選擇店別', false); return; }
      payload.store_id = parseInt(storeEl.value, 10);
    } else {
      payload.role = 'employee';
      payload.store_id = identity.store_id; // 由 index 注入；缺則後端擋
    }
```

改為：

```js
    if (isSuper) {
      const noStore = role === 'accountant' || role === 'super_admin';
      if (!noStore) {
        const storeEl = container.querySelector('#acc-store');
        if (!storeEl || !storeEl.value) { setMsg('請選擇店別', false); return; }
        payload.store_id = parseInt(storeEl.value, 10);
      }
      // 會計/經理不帶 store_id（後端強制 null）
    } else {
      payload.role = 'employee';
      payload.store_id = identity.store_id; // 由 index 注入；缺則後端擋
    }
```

- [ ] **Step 3: storeCell 對會計/經理顯示「無」**

`admin_accounts.js` `storeCell(u)`，在函式最前面加一行早退：

```js
  function storeCell(u) {
    if (u.role === 'accountant' || u.role === 'super_admin') return '無';   // 跨店角色不綁店
```

（其餘邏輯不變。改角色成功後既有 `loadList()` 會重繪，後端已把 store 清 null → 此處顯示「無」。）

- [ ] **Step 4: bump SW**

`app/static/sw.js:10`：`const CACHE_NAME = 'calc-v98';` → `const CACHE_NAME = 'calc-v99';`

- [ ] **Step 5: 語法 + 全前端測試**

Run: `node --check app/static/js/admin_accounts.js && echo SYNTAX_OK`
Expected: `SYNTAX_OK`

Run: `node --test tests/js/*.mjs`
Expected: 86 綠。

- [ ] **Step 6: Commit**

```bash
git add app/static/js/admin_accounts.js app/static/sw.js
git commit -m "feat(accounts): 建帳號/列表角色選會計or經理即免綁店別（隱藏店別、列表顯示無）+ bump SW calc-v99"
```

---

### Task 3: 裝置核准改 modal + 建新帳號同店別規則（admin_devices.js）

**Files:**
- Modify: `app/static/js/admin_devices.js`（`showApprove`、`confirmApprove`、移除 `#dev-approve-panel`）
- Modify: `app/static/sw.js:10`（`calc-v99`→`calc-v100`）

**Interfaces:**
- Produces: 核准表單為彈出 modal；建新帳號選會計/經理時免綁店。
- 註：DOM 呈現，無新增 node 測試；手動 QA + review。

- [ ] **Step 1: 移除底部 panel 容器**

`admin_devices.js` 列表 innerHTML（現況約 67 行）移除 `<div id="dev-approve-panel"></div>` 那行（其上方 `</div>` 之後直接結束模板）。

- [ ] **Step 2: showApprove 改建 modal**

把 `showApprove(did, users)`（現況 78–105 行）整個改為：

```js
  function showApprove(did, users) {
    const userOpts = users.map((u) => `<option value="${u.id}">${escapeHtml(u.name)}（${roleLabel(u.role)}）</option>`).join('');
    const storeOpts = stores.map((s) => `<option value="${s.id}">${escapeHtml(s.name)}</option>`).join('');
    const bd = document.createElement('div');
    bd.className = 'wk-modal-backdrop open';
    bd.innerHTML = `<div class="wk-modal" role="dialog" aria-modal="true">
      <div class="wk-modal-head"><div class="wk-modal-title">核准裝置 #${did}</div>
        <button class="wk-modal-x" type="button" aria-label="關閉">×</button></div>
      <div class="wk-modal-body" style="display:flex;flex-direction:column;gap:10px;">
        <label><input type="radio" name="ap-mode" value="bind" checked> 綁到現有使用者</label>
        <select class="wk-select" id="ap-bind">${userOpts || '<option value="">（無可綁定使用者）</option>'}</select>
        <label><input type="radio" name="ap-mode" value="new"> 建新帳號並綁定</label>
        <div class="wk-toolbar-row">
          <input class="wk-input" type="text" id="ap-nu-name" placeholder="姓名" autocomplete="off">
          <input class="wk-input" type="password" id="ap-nu-pw" placeholder="6位密碼" inputmode="numeric" maxlength="6" autocomplete="off">
          ${isSuper ? `<select class="wk-select" id="ap-nu-role"><option value="employee">員工</option><option value="manager">主管</option><option value="accountant">會計</option><option value="super_admin">經理</option></select><select class="wk-select" id="ap-nu-store">${storeOpts}</select>` : `<input type="hidden" id="ap-nu-role" value="employee">`}
        </div>
        ${isSuper
          ? `<label><input type="radio" name="ap-mode" value="bare"> 裸核准（僅指派店）</label><select class="wk-select" id="ap-bare-store">${storeOpts}</select>`
          : `<label><input type="radio" name="ap-mode" value="bare"> 裸核准（歸本店）</label>`}
      </div>
      <div class="wk-modal-foot">
        <button class="wk-btn wk-btn-secondary" id="ap-cancel" type="button">取消</button>
        <button class="wk-btn wk-btn-primary" id="ap-confirm" type="button">確認核准</button>
      </div></div>`;
    document.body.appendChild(bd);
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    const close = () => { bd.remove(); document.removeEventListener('keydown', onKey); };
    document.addEventListener('keydown', onKey);
    bd.addEventListener('click', (e) => { if (e.target === bd) close(); });
    bd.querySelector('.wk-modal-x').addEventListener('click', close);
    bd.querySelector('#ap-cancel').addEventListener('click', close);
    const pw = bd.querySelector('#ap-nu-pw');
    pw.addEventListener('input', () => { pw.value = pw.value.replace(/\D/g, '').slice(0, 6); });
    const roleSel = bd.querySelector('#ap-nu-role');
    const storeSel = bd.querySelector('#ap-nu-store');
    if (roleSel && storeSel && roleSel.tagName === 'SELECT') {
      const sync = () => { storeSel.style.display = (roleSel.value === 'accountant' || roleSel.value === 'super_admin') ? 'none' : ''; };
      roleSel.addEventListener('change', sync); sync();
    }
    bd.querySelector('#ap-confirm').addEventListener('click', () => confirmApprove(did, bd, close));
  }
```

- [ ] **Step 3: confirmApprove 吃 modal + 建新帳號依角色帶店**

把 `confirmApprove(did, panel)`（現況 107–138 行）簽章改為 `confirmApprove(did, panel, close)`；把 `new` 分支的帶店邏輯（現況約 122–125 行）：

```js
      const nu = { name, password: p, role };
      if (isSuper) {
        const nuStore = panel.querySelector('#ap-nu-store');
        nu.store_id = nuStore ? parseInt(nuStore.value, 10) : undefined;
      }
      payload = { new_user: nu };
```

改為：

```js
      const nu = { name, password: p, role };
      if (isSuper && role !== 'accountant' && role !== 'super_admin') {
        const nuStore = panel.querySelector('#ap-nu-store');
        nu.store_id = nuStore ? parseInt(nuStore.value, 10) : undefined;
      }
      payload = { new_user: nu };
```

並把成功分支（現況約 134 行）的 `panel.innerHTML = ''` 改為 `close()`：

```js
      if (status === 200 && data.status === 'ok') { setMsg('已核准（換機會自動撤舊）', true); close(); await loadList(); }
```

- [ ] **Step 4: bump SW**

`app/static/sw.js:10`：`const CACHE_NAME = 'calc-v99';` → `const CACHE_NAME = 'calc-v100';`

- [ ] **Step 5: 語法 + 殘留確認 + 全前端測試**

Run: `node --check app/static/js/admin_devices.js && echo SYNTAX_OK`
Expected: `SYNTAX_OK`

Run: `grep -n "dev-approve-panel" app/static/js/admin_devices.js`
Expected: 無輸出（底部 panel 已移除）。

Run: `node --test tests/js/*.mjs`
Expected: 86 綠。

- [ ] **Step 6: Commit**

```bash
git add app/static/js/admin_devices.js app/static/sw.js
git commit -m "feat(devices): 裝置核准改彈出視窗 + 建新帳號選會計or經理免綁店 + bump SW calc-v100"
```

---

## Self-Review

**1. Spec coverage：**
- A 裝置核准 modal → Task 3（showApprove 建 modal、confirmApprove 吃 modal、移除底部 panel）✅。
- C 會計/經理免綁店：後端 → Task 1（create_user 強制 null + employee/manager 需店；set_user_role 清店）✅；經理建帳號表單 → Task 2（toggle + createUser）✅；列表顯示 → Task 2（storeCell 無）✅；裝置核准建新帳號 → Task 3（toggle + confirmApprove）✅。
- 主管不動 → 三任務皆不改 manager 分支/`_manages`/`set_user_role` 授權 ✅。
- bump SW → Task 2 v99、Task 3 v100（Task 1 純後端不 bump）✅。

**2. Placeholder scan：** 無 TBD/TODO；每 code step 含完整改前/改後與精確指令。✅

**3. Type consistency：** role 常值集合 `{accountant, super_admin}`/`{employee, manager}` 前後端一致；`confirmApprove(did, panel, close)` 簽章與呼叫端一致；`CACHE_NAME` v98→v99→v100 連號；後端錯誤訊息 `store required` 與測試斷言一致；modal class 名與 wk_modal.js 一致。✅
