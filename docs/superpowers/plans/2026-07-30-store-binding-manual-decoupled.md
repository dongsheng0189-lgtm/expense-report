# 店別綁定改手動選擇、與角色脫鉤 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 店別綁定改成手動選擇（下拉多「不選店」、預設不選店）、與角色完全脫鉤；經理自由選店/主管鎖本店；裝置核准拿掉裸核准、「綁現有使用者」依店別過濾（主管本店、經理全部店/選店）。反轉批4的角色↔店別耦合。

**Architecture:** 後端 `admin/routes.py` 去除 create_user/set_user_role/approve_device 的角色↔店別耦合（store 全程可 null）。前端 `admin_accounts.js`/`admin_devices.js` 店別改一律顯示的下拉（不選店預設、super 自由/manager 鎖本店 disabled）；裝置 modal 去裸核准 + 綁定清單店別過濾。

**Tech Stack:** Flask/pytest；前端 ES module；`node --test`；PWA sw.js。

## Global Constraints

- **店別與角色脫鉤**：任何角色都可綁店或不綁店（None），由建立者決定。拿掉批4「會計/經理→null」「員工/主管→需店」。
- **主管維持限制**：只能建當店員工（create_user manager 分支 role!=employee 或 store!=本店→403 不變）；主管的店別 UI 鎖本店。
- 店別下拉一律顯示**店碼 `s.code`**（非中文名）；多一個「不選店」(value="") 選項、super_admin 預設選中。
- 動 `app/static/*` 必同 commit bump sw：Task 2 `calc-v100`→`v101`；Task 3 `v101`→`v102`。Task 1 純後端不 bump。

---

### Task 1: 後端去角色↔店別耦合 + 改測試（create_user / set_user_role / approve_device, TDD）

**Files:**
- Modify: `app/admin/routes.py`
- Test: `tests/test_admin_role_store_binding.py`（改寫反映新語意）

- [ ] **Step 1: 改寫測試（先紅）**

把 `tests/test_admin_role_store_binding.py` 內**除了** `test_manager_create_non_employee_stays_403`（保留不動）外的測試，改成新語意（其餘測試整批替換為下列）：

```python
def test_create_employee_without_store_ok_null(app):
    ids = _base(app)
    c = _login_as(app, ids["sa"])
    r = c.post("/admin/users", json={"name": "員工", "password": "123456", "role": "employee"})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        assert User.query.filter_by(name="員工").one().store_id is None


def test_create_accountant_keeps_store_if_given(app):
    ids = _base(app)
    c = _login_as(app, ids["sa"])
    r = c.post("/admin/users", json={"name": "會計", "password": "123456",
                                     "role": "accountant", "store_id": ids["a"]})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        assert User.query.filter_by(name="會計").one().store_id == ids["a"]


def test_set_role_does_not_touch_store(app):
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
        assert u.role == "accountant" and u.store_id == ids["a"]   # 店別不因改角色被清


def test_approve_device_create_no_store_ok(app):
    ids = _base(app)
    with app.app_context():
        pend = Device(client_uid="devPend", store_id=None, is_approved=False)
        db.session.add(pend); db.session.commit()
        pend_id = pend.id
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/devices/{pend_id}/approve",
               json={"new_user": {"name": "會計A", "password": "123456", "role": "accountant"}})
    assert r.get_json()["status"] == "ok"
    with app.app_context():
        assert User.query.filter_by(name="會計A").one().store_id is None
        assert db.session.get(Device, pend_id).store_id is None


def test_approve_device_nothing_to_approve_400(app):
    ids = _base(app)
    with app.app_context():
        pend = Device(client_uid="devPend2", store_id=None, is_approved=False)
        db.session.add(pend); db.session.commit()
        pend_id = pend.id
    c = _login_as(app, ids["sa"])
    r = c.post(f"/admin/devices/{pend_id}/approve", json={})
    assert r.status_code == 400
    assert r.get_json()["message"] == "nothing to approve"
```

Run: `.venv/bin/python -m pytest tests/test_admin_role_store_binding.py -q` → 新測試多數 FAIL（現況仍有批4耦合/裸核准）。

- [ ] **Step 2: create_user 去不變式**

`app/admin/routes.py` `create_user`，把（現況）：

```python
    if actor.role == "manager":
        if role != "employee" or store_id != actor.store_id:
            return jsonify(status="error", message="forbidden"), 403
    # 角色↔店別不變式：會計/經理不綁店（強制 null）；員工/主管需有店。
    if role in ("accountant", "super_admin"):
        store_id = None
    elif store_id is None:
        return jsonify(status="error", message="store required"), 400
```

改為：

```python
    if actor.role == "manager":
        if role != "employee" or store_id != actor.store_id:
            return jsonify(status="error", message="forbidden"), 403
    # 店別與角色脫鉤：store_id 依傳入（None 允許），不因角色強制。
```

- [ ] **Step 3: set_user_role 去清店**

把（現況）：

```python
    target.role = role
    if role in ("accountant", "super_admin"):
        target.store_id = None   # 會計/經理不綁店
    db.session.commit()
    return jsonify(status="ok")
```

改為：

```python
    target.role = role
    db.session.commit()
    return jsonify(status="ok")
```

- [ ] **Step 4: approve_device 去裸核准 + 店別自由**

把 `approve_device` 內（現況 386–443 行，`resolved_store_id = None` 到 `if store_required and resolved_store_id is None: 400` 這整段）：

```python
    resolved_store_id = None
    store_required = True   # 裝置預設需綁一家店；會計/經理(跨店角色)帳號＝認證用、裝置不綁店

    if new_user:
        name = (new_user.get("name") or "").strip()
        password = str(new_user.get("password") or "")
        role = new_user.get("role") or "employee"
        if not name or not password:
            return jsonify(status="error", message="name/password required"), 400
        if role not in ROLES:
            return jsonify(status="error", message="invalid role"), 400
        if actor.role == "manager":
            if role != "employee":
                return jsonify(status="error", message="forbidden"), 403
            resolved_store_id = actor.store_id
        elif role in ("accountant", "super_admin"):   # super_admin 建跨店角色：帳號與裝置皆不綁店
            resolved_store_id = None
            store_required = False
        else:  # super_admin 建員工/主管：需綁店
            try:
                resolved_store_id = int(new_user.get("store_id"))
            except (TypeError, ValueError):
                return jsonify(status="error", message="invalid store_id"), 400
            if db.session.get(Store, resolved_store_id) is None:
                return jsonify(status="error", message="store not found"), 400
        if not is_valid_pin(password):
            return jsonify(status="error", message="pin must be 6 digits"), 400
        u = User(name=name, role=role, store_id=resolved_store_id)
        u.set_password(password)
        db.session.add(u); db.session.flush()
        bound_user_id = u.id

    elif bound_user_id is not None:
        try:
            bound_user_id = int(bound_user_id)
        except (TypeError, ValueError):
            return jsonify(status="error", message="invalid bound_user_id"), 400
        target = db.session.get(User, bound_user_id)
        if target is None:
            return jsonify(status="error", message="user not found"), 404
        if not _manages(actor, target):
            return jsonify(status="error", message="forbidden"), 403
        resolved_store_id = target.store_id
        if target.role in ("accountant", "super_admin"):   # 綁跨店角色帳號：裝置不綁店
            store_required = False

    else:
        # 裸核准（不換新機也不換帳號）：無帳號可判跨店，裝置歸屬仍需明確指派
        if actor.role == "manager":
            resolved_store_id = actor.store_id
        else:  # super_admin
            try:
                resolved_store_id = int(data.get("store_id"))
            except (TypeError, ValueError):
                return jsonify(status="error", message="store_id required"), 400
            if db.session.get(Store, resolved_store_id) is None:
                return jsonify(status="error", message="store not found"), 400

    if store_required and resolved_store_id is None:
        return jsonify(status="error", message="store could not be resolved"), 400
```

改為（店別脫鉤：super_admin 建帳號店別自由 None 允許；移除裸核准分支；移除 store_required guard）：

```python
    resolved_store_id = None

    if new_user:
        name = (new_user.get("name") or "").strip()
        password = str(new_user.get("password") or "")
        role = new_user.get("role") or "employee"
        if not name or not password:
            return jsonify(status="error", message="name/password required"), 400
        if role not in ROLES:
            return jsonify(status="error", message="invalid role"), 400
        if actor.role == "manager":
            if role != "employee":
                return jsonify(status="error", message="forbidden"), 403
            resolved_store_id = actor.store_id
        else:  # super_admin：店別自由（不選店/None 允許，有值則驗證）
            raw = new_user.get("store_id")
            if raw is not None and raw != "":
                try:
                    resolved_store_id = int(raw)
                except (TypeError, ValueError):
                    return jsonify(status="error", message="invalid store_id"), 400
                if db.session.get(Store, resolved_store_id) is None:
                    return jsonify(status="error", message="store not found"), 400
        if not is_valid_pin(password):
            return jsonify(status="error", message="pin must be 6 digits"), 400
        # 建帳號必須錄臉（與 create_user 一致；base64/current_app/encode_face_async 該檔已 import）
        face_image = new_user.get("face_image")
        encoding = None
        if face_image:
            try:
                img_bytes = base64.b64decode(str(face_image).split(",")[-1])
            except Exception:
                img_bytes = b""
            encoding = encode_face_async(img_bytes)
            if encoding is None:
                return jsonify(status="face_not_found", message="未偵測到人臉，請重新錄臉"), 400
        elif current_app.config.get("REQUIRE_FACE_ON_CREATE", True):
            return jsonify(status="face_required", message="必須先錄臉才能建立帳號"), 400
        u = User(name=name, role=role, store_id=resolved_store_id)
        u.set_password(password)
        if encoding is not None:
            import numpy as np
            u.face_encoding = np.asarray(encoding, dtype=np.float64).tobytes()
        db.session.add(u); db.session.flush()
        bound_user_id = u.id

    elif bound_user_id is not None:
        try:
            bound_user_id = int(bound_user_id)
        except (TypeError, ValueError):
            return jsonify(status="error", message="invalid bound_user_id"), 400
        target = db.session.get(User, bound_user_id)
        if target is None:
            return jsonify(status="error", message="user not found"), 404
        if not _manages(actor, target):
            return jsonify(status="error", message="forbidden"), 403
        resolved_store_id = target.store_id

    else:
        return jsonify(status="error", message="nothing to approve"), 400
```

（其後 `device.store_id = resolved_store_id`（可為 None）與 `device.is_approved = True` 不動。）

- [ ] **Step 4b: approve_device 錄臉測試（`tests/test_create_user_face.py`，REQUIRE_FACE_ON_CREATE=True 配置）**

在 `tests/test_create_user_face.py` 末尾加（沿用該檔 `_Cfg`/`app`/`_c`；建一個 pending 裝置後核准建新帳號）：

```python
def test_approve_device_new_user_requires_face(app):
    with app.app_context():
        pend = Device(client_uid="devPend", store_id=None, is_approved=False)
        db.session.add(pend); db.session.commit()
        pend_id = pend.id
    r = _c(app).post(f"/admin/devices/{pend_id}/approve",
                     json={"new_user": {"name": "無臉員工", "password": "222222", "role": "employee", "store_id": app._store}})
    assert r.status_code == 400 and r.get_json()["status"] == "face_required"
    with app.app_context():
        assert User.query.filter_by(name="無臉員工").first() is None


def test_approve_device_new_user_with_face_stores_encoding(app, monkeypatch):
    monkeypatch.setattr("app.admin.routes.encode_face_async", lambda *_a, **_k: np.zeros(128))
    with app.app_context():
        pend = Device(client_uid="devPend2", store_id=None, is_approved=False)
        db.session.add(pend); db.session.commit()
        pend_id = pend.id
    r = _c(app).post(f"/admin/devices/{pend_id}/approve",
                     json={"new_user": {"name": "有臉員工", "password": "222222", "role": "employee",
                                        "store_id": app._store, "face_image": "data:x"}})
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    with app.app_context():
        u = User.query.filter_by(name="有臉員工").first()
        assert u is not None and u.face_encoding is not None
```

- [ ] **Step 5: 跑測試（綠）+ 全套不回歸**

Run: `.venv/bin/python -m pytest tests/test_admin_role_store_binding.py tests/test_admin_devices.py tests/test_admin_store_account.py tests/test_admin_lists.py tests/test_create_user_face.py -q`
Expected: 全綠（含改寫後測試 + `test_manager_create_non_employee_stays_403` 仍綠）。

- [ ] **Step 6: Commit**

```bash
git add app/admin/routes.py tests/test_admin_role_store_binding.py tests/test_create_user_face.py
git commit -m "feat(admin): 店別與角色脫鉤 + approve_device 去裸核准/店別自由/建新帳號必錄臉存臉"
```

---

### Task 2: 帳號表單/列表店別改手動下拉（admin_accounts.js）

**Files:**
- Modify: `app/static/js/admin_accounts.js`（renderCreateForm、createUser、storeCell）
- Modify: `app/static/sw.js:10`（`calc-v100`→`calc-v101`）

- [ ] **Step 1: renderCreateForm — 店別一律下拉、去 toggle**

把 `renderCreateForm` 的 `storeSel`（現況 isSuper ? select(name) : ''）改為：

```js
    const ownCode = (stores.find((s) => s.id === identity.store_id) || {}).code || '';
    const storeSel = isSuper
      ? `<select class="wk-select" id="acc-store"><option value="" selected>不選店</option>${stores.map((s) => `<option value="${s.id}">${escapeHtml(s.code)}</option>`).join('')}</select>`
      : `<select class="wk-select" id="acc-store" disabled><option value="${identity.store_id}">${escapeHtml(ownCode)}</option></select>`;
```

並**移除** renderCreateForm 末尾批4加的角色→店別 toggle 區塊（`const roleEl = ...; if (isSuper && roleEl && storeEl) { syncStore... }` 整段刪除）。

- [ ] **Step 2: createUser — 店別依選擇（不選店＝null）**

把 `createUser` 的 isSuper 分支（現況會計/經理略過店的那段）：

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

改為：

```js
    if (isSuper) {
      const storeEl = container.querySelector('#acc-store');
      const v = storeEl ? storeEl.value : '';
      payload.store_id = v ? parseInt(v, 10) : null;   // 不選店 → null
    } else {
      payload.role = 'employee';
      payload.store_id = identity.store_id;
    }
```

- [ ] **Step 3: storeCell — 經理下拉(不選店+店碼)可改 / 主管只讀本店**

把 `storeCell(u)`（現況）整個改為：

```js
    function storeCell(u) {
      if (!isSuper) {
        // 主管：店別只讀（鎖本店），顯示店碼
        return escapeHtml(u.store_id != null ? String(storeMap[u.store_id] || u.store_id) : '—');
      }
      const nullOpt = `<option value=""${u.store_id == null ? ' selected' : ''}>不選店</option>`;
      const opts = stores.map((s) =>
        `<option value="${s.id}"${s.id === u.store_id ? ' selected' : ''}>${escapeHtml(s.code)}</option>`).join('');
      return `<select data-storesel="${u.id}">${nullOpt}${opts}</select>`;
    }
```

（確認 data-storesel 的 change handler 會把空字串送成 null——現況該 handler 已支援 super 的「（無）」空值，讀該 handler 確認；若否則補 `sel.value === '' ? null : parseInt(...)`。）

- [ ] **Step 4: bump SW** `calc-v100`→`calc-v101`。

- [ ] **Step 5: 語法 + 全前端測試**

Run: `node --check app/static/js/admin_accounts.js && echo SYNTAX_OK`
Run: `node --test tests/js/*.mjs` → 86 綠。

- [ ] **Step 6: Commit**

```bash
git add app/static/js/admin_accounts.js app/static/sw.js
git commit -m "feat(accounts): 店別改手動下拉(不選店預設/經理自由/主管鎖本店)、與角色脫鉤 + bump SW calc-v101"
```

---

### Task 3: 裝置核准 modal 去裸核准 + 店別下拉 + 綁定清單依店別過濾（admin_devices.js）

**Files:**
- Modify: `app/static/js/admin_devices.js`（loadUsers、showApprove、confirmApprove）
- Modify: `app/static/sw.js:10`（`calc-v101`→`calc-v102`）

- [ ] **Step 1: loadUsers — 經理載入全部使用者**

把 `loadUsers` 內：

```js
      const { status, data } = await api.getUsers(isSuper ? storeId : undefined);
```

改為（super_admin 載全部供 modal client-side 過濾；manager 仍後端 scope 本店）：

```js
      const { status, data } = await api.getUsers(isSuper ? null : undefined);
```

- [ ] **Step 1b: import Camera（建新帳號錄臉用）**

在 `admin_devices.js` 檔頭 import 區加：

```js
import { Camera } from './camera.js';
```

- [ ] **Step 2: showApprove — 去裸核准、店別下拉、綁定店別過濾**

把 `showApprove(did, users)` 整個函式改為：

```js
  function showApprove(did, users) {
    const roleOpts = '<option value="employee">員工</option><option value="manager">主管</option><option value="accountant">會計</option><option value="super_admin">經理</option>';
    const storeOptsCode = stores.map((s) => `<option value="${s.id}">${escapeHtml(s.code)}</option>`).join('');
    const ownCode = (stores.find((s) => s.id === identity.store_id) || {}).code || '';
    const bindUserOpts = (list) => (list.map((u) => `<option value="${u.id}">${escapeHtml(u.name)}（${roleLabel(u.role)}）</option>`).join('') || '<option value="">（無可綁定使用者）</option>');
    const bindStoreFilter = isSuper
      ? `<select class="wk-select" id="ap-bind-store"><option value="" selected>全部店</option>${storeOptsCode}</select>`
      : '';
    const newStoreSel = isSuper
      ? `<select class="wk-select" id="ap-nu-store"><option value="" selected>不選店</option>${storeOptsCode}</select>`
      : `<select class="wk-select" id="ap-nu-store" disabled><option value="${identity.store_id}">${escapeHtml(ownCode)}</option></select>`;
    const bd = document.createElement('div');
    bd.className = 'wk-modal-backdrop open';
    bd.innerHTML = `<div class="wk-modal" role="dialog" aria-modal="true">
      <div class="wk-modal-head"><div class="wk-modal-title">核准裝置 #${did}</div>
        <button class="wk-modal-x" type="button" aria-label="關閉">×</button></div>
      <div class="wk-modal-body" style="display:flex;flex-direction:column;gap:10px;">
        <label><input type="radio" name="ap-mode" value="bind" checked> 綁到現有使用者</label>
        ${bindStoreFilter}
        <select class="wk-select" id="ap-bind">${bindUserOpts(users)}</select>
        <label><input type="radio" name="ap-mode" value="new"> 建新帳號並綁定</label>
        <div class="wk-toolbar-row">
          <input class="wk-input" type="text" id="ap-nu-name" placeholder="姓名" autocomplete="off">
          <input class="wk-input" type="password" id="ap-nu-pw" placeholder="6位密碼" inputmode="numeric" maxlength="6" autocomplete="off">
          ${isSuper ? `<select class="wk-select" id="ap-nu-role">${roleOpts}</select>` : '<input type="hidden" id="ap-nu-role" value="employee">'}
          ${newStoreSel}
          <button class="wk-btn wk-btn-secondary" id="ap-nu-cap" type="button">錄臉</button>
          <span class="ap-face-status" id="ap-nu-cap-status" style="color:#888;">未錄臉（必填）</span>
        </div>
        <video id="ap-nu-video" autoplay playsinline muted class="ap-video" style="display:none;"></video>
        <canvas id="ap-nu-canvas" style="display:none;"></canvas>
      </div>
      <div class="wk-modal-foot">
        <button class="wk-btn wk-btn-secondary" id="ap-cancel" type="button">取消</button>
        <button class="wk-btn wk-btn-primary" id="ap-confirm" type="button">確認核准</button>
      </div></div>`;
    document.body.appendChild(bd);
    const cam = new Camera(bd.querySelector('#ap-nu-video'), bd.querySelector('#ap-nu-canvas'));
    let pendingFace = null;
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    const close = () => { cam.stop(); bd.remove(); document.removeEventListener('keydown', onKey); };
    document.addEventListener('keydown', onKey);
    bd.addEventListener('click', (e) => { if (e.target === bd) close(); });
    bd.querySelector('.wk-modal-x').addEventListener('click', close);
    bd.querySelector('#ap-cancel').addEventListener('click', close);
    const pw = bd.querySelector('#ap-nu-pw');
    pw.addEventListener('input', () => { pw.value = pw.value.replace(/\D/g, '').slice(0, 6); });
    // 建新帳號錄臉（兩段式：開相機→拍攝；影像不落地、擷取後即關）
    const capBtn = bd.querySelector('#ap-nu-cap');
    const capSt = bd.querySelector('#ap-nu-cap-status');
    const vid = bd.querySelector('#ap-nu-video');
    capBtn.addEventListener('click', async () => {
      if (!cam.isRecording) {
        try { await cam.start(); vid.style.display = 'block'; capBtn.textContent = '拍攝';
          capSt.textContent = '對準鏡頭後按「拍攝」'; capSt.style.color = '#888'; }
        catch (e) { capSt.textContent = '無法開啟鏡頭'; capSt.style.color = '#c62828'; }
        return;
      }
      pendingFace = cam.capture();
      cam.stop(); vid.style.display = 'none';
      capBtn.textContent = '重拍'; capSt.textContent = '✓ 已錄臉'; capSt.style.color = '#2e7d32';
    });
    const bindStoreSel = bd.querySelector('#ap-bind-store');
    const bindSel = bd.querySelector('#ap-bind');
    if (bindStoreSel) {
      // 經理：綁定清單依店別過濾（全部店＝全部；選店＝該店；store_id=null 帳號僅全部店出現）
      bindStoreSel.addEventListener('change', () => {
        const sid = bindStoreSel.value;
        const list = sid ? users.filter((u) => String(u.store_id) === sid) : users;
        bindSel.innerHTML = bindUserOpts(list);
      });
    }
    bd.querySelector('#ap-confirm').addEventListener('click', () => confirmApprove(did, bd, close, () => pendingFace));
  }
```

- [ ] **Step 3: confirmApprove — 去 bare、new 店別依選擇 + 必錄臉**

把 `confirmApprove(did, panel, close)` 整個函式改為：

```js
  async function confirmApprove(did, panel, close, getFace) {
    const mode = panel.querySelector('input[name="ap-mode"]:checked').value;
    const btn = panel.querySelector('#ap-confirm');
    let payload = {};
    if (mode === 'bind') {
      const v = panel.querySelector('#ap-bind').value;
      if (!v) { setMsg('請選擇使用者', false); return; }
      payload = { bound_user_id: parseInt(v, 10) };
    } else if (mode === 'new') {
      const name = panel.querySelector('#ap-nu-name').value.trim();
      const p = panel.querySelector('#ap-nu-pw').value;
      const role = panel.querySelector('#ap-nu-role').value;
      if (!name) { setMsg('請填姓名', false); return; }
      if (!isValidPin(p)) { setMsg('密碼需為 6 位數字', false); return; }
      const face = getFace ? getFace() : null;
      if (!face) { setMsg('請先錄臉才能建立帳號', false); return; }
      const nu = { name, password: p, role, face_image: face };
      if (isSuper) {
        const v = panel.querySelector('#ap-nu-store').value;
        nu.store_id = v ? parseInt(v, 10) : null;   // 不選店 → null
      }
      payload = { new_user: nu };
    }
    if (btn) btn.disabled = true;
    try {
      const { status, data } = await api.approveDevice(did, payload);
      if (status === 200 && data.status === 'ok') { setMsg('已核准（換機會自動撤舊）', true); close(); await loadList(); }
      else if (status === 403) { setMsg('無權限', false); if (btn) btn.disabled = false; }
      else { setMsg('核准失敗（' + (data.message || '') + '）', false); if (btn) btn.disabled = false; }
    } catch (e) { setMsg('核准失敗，請重試', false); if (btn) btn.disabled = false; }
  }
```

- [ ] **Step 4: bump SW** `calc-v101`→`calc-v102`。

- [ ] **Step 5: 語法 + 殘留確認 + 全前端測試**

Run: `node --check app/static/js/admin_devices.js && echo SYNTAX_OK`
Run: `grep -n "ap-bare\|裸核准" app/static/js/admin_devices.js` → 無輸出（裸核准已移除）。
Run: `grep -n "ap-nu-cap\|Camera" app/static/js/admin_devices.js` → 命中（錄臉按鈕 + Camera import）。
Run: `node --test tests/js/*.mjs` → 86 綠。

- [ ] **Step 6: Commit**

```bash
git add app/static/js/admin_devices.js app/static/sw.js
git commit -m "feat(devices): 核准去裸核准 + 建帳號店別手動(不選店) + 建新帳號必錄臉 + 綁定清單依店別過濾 + bump SW calc-v102"
```

---

## Self-Review

**1. Spec coverage：** 店別手動下拉(不選店/super 自由/manager 鎖) → Task2 Step1-3 + Task3 Step2 ✅；角色脫鉤後端 → Task1 Step2-3 ✅；去裸核准 → Task1 Step4 + Task3 Step2-3 ✅；裝置 store 可 null → Task1 Step4 ✅；綁定清單過濾(主管本店/經理全部店選店) → Task3 Step1+2 ✅；主管限制不變 → Task1 create_user manager 分支保留 + test_manager_create_non_employee_stays_403 ✅；**特性D 裝置核准建新帳號必錄臉** → 後端 Task1 Step4(face 存臉)+Step4b(2 測試)、前端 Task3 Step1b(import Camera)+Step2(video/canvas/錄臉兩段式+close 時 cam.stop)+Step3(confirm 要求 face) ✅。

**2. Placeholder scan：** 無 TBD/TODO；每 code step 完整改前/改後。Task2 Step3 的 data-storesel handler 確認為明述動作（讀既有 handler，非佔位）。✅

**3. Type consistency：** store 下拉 value="" ＝不選店→前端 null→後端 None；`getUsers(isSuper?null:undefined)` 兩者皆無 query(super 全部/manager 本店由後端 scope)；`nothing to approve` 訊息前後端一致；sw v100→v101→v102 連號。✅
