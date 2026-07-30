# 交班/結班二次確認 + session 過期踢回計算機 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 交班/結班改為二次確認才生效並移除「取消上一次」按鍵；session 過期時前端直接把使用者踢回計算機（登入畫面）。

**Architecture:** 兩個獨立前端調整。特性 B 新增純模組 `session_guard.js`（可 node 測），接進 6 個 fetch wrapper，偵測 401 `session_expired`/`not_logged_in` 就硬導回 `/`。特性 A 在手機/桌面兩處 action bar 的交班/結班 handler 前置既有 `wkConfirm`，並移除 undo 按鍵 markup + handler。

**Tech Stack:** 前端純 ES module；測試 `node --test tests/js/*.mjs`；PWA service worker 快取版本 `app/static/sw.js`。

## Global Constraints

- 動到 `app/static/*` 的 js/css **同 commit bump `app/static/sw.js` 的 `CACHE_NAME`**（現值 `calc-v91`）。Task 1 bump `calc-v91`→`calc-v92`；Task 2 bump `calc-v92`→`calc-v93`。
- 前端不輪詢；本改動只在既有 fetch 回應路徑上加副作用，不新增輪詢。
- `wkConfirm({title, desc, okLabel='確定', danger=false}) => Promise<boolean>`（確定→true；取消/X/背景/Esc→false），來自 `app/static/js/wk_modal.js`。
- 後端 `/audit/handover/undo` 與 `api.auditUndo` **不移除**（保留休眠，可逆）。
- `reauth_required`（PIN 鎖）行為維持不動——不清 session、不導向。

---

### Task 1: session_guard.js + 接進 6 個 fetch wrapper（特性 B）

**Files:**
- Create: `app/static/js/session_guard.js`
- Test: `tests/js/session_guard.test.mjs`
- Modify: `app/static/js/mb_util.js`、`app/static/js/admin_api.js`、`app/static/js/reports_api.js`、`app/static/js/periods_api.js`、`app/static/js/reconcile_api.js`、`app/static/js/expenses_api.js`（各加 import + 一行呼叫）
- Modify: `app/static/sw.js:10`（`CACHE_NAME` `calc-v91`→`calc-v92`）

**Interfaces:**
- Produces:
  - `isSessionExpired(status, data) => boolean`：`status===401 && data 存在 && data.status ∈ {'session_expired','not_logged_in'}`。
  - `reportIfSessionExpired(status, data) => void`：命中且尚未踢出時，設 `globalThis.window.location.href = '/'`（模組內 `_kicked` flag 防重複導向）。
  - `__resetForTests() => void`：僅測試用，把 `_kicked` 歸零。
- Consumes: 各 fetch wrapper 既有的 `reportIfReauthRequired(status, data)` 呼叫點作為錨（在其後新增一行）。

- [ ] **Step 1: Write the failing test**

建立 `tests/js/session_guard.test.mjs`：

```js
import { test } from 'node:test';
import assert from 'node:assert';
import {
  isSessionExpired, reportIfSessionExpired, __resetForTests,
} from '../../app/static/js/session_guard.js';

test('isSessionExpired：401 + session_expired / not_logged_in 為 true', () => {
  assert.equal(isSessionExpired(401, { status: 'session_expired' }), true);
  assert.equal(isSessionExpired(401, { status: 'not_logged_in' }), true);
});

test('isSessionExpired：其他情況為 false', () => {
  assert.equal(isSessionExpired(401, { status: 'reauth_required' }), false);
  assert.equal(isSessionExpired(401, { status: 'location_blocked' }), false);
  assert.equal(isSessionExpired(200, { status: 'ok' }), false);
  assert.equal(isSessionExpired(401, null), false);
  assert.equal(isSessionExpired(401, undefined), false);
});

test('reportIfSessionExpired：命中時導回 /，且冪等（第二次不重複導）', () => {
  __resetForTests();
  const w = { location: { href: '/audit' } };
  globalThis.window = w;
  reportIfSessionExpired(401, { status: 'session_expired' });
  assert.equal(w.location.href, '/');
  // 已踢出後，換新的 location 再呼叫也不再導向
  const w2 = { location: { href: '/reports' } };
  globalThis.window = w2;
  reportIfSessionExpired(401, { status: 'not_logged_in' });
  assert.equal(w2.location.href, '/reports');
  delete globalThis.window;
});

test('reportIfSessionExpired：非命中不導向', () => {
  __resetForTests();
  const w = { location: { href: '/audit' } };
  globalThis.window = w;
  reportIfSessionExpired(200, { status: 'ok' });
  reportIfSessionExpired(401, { status: 'reauth_required' });
  assert.equal(w.location.href, '/audit');
  delete globalThis.window;
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `node --test tests/js/session_guard.test.mjs`
Expected: FAIL（`Cannot find module '.../session_guard.js'`）

- [ ] **Step 3: Create session_guard.js**

建立 `app/static/js/session_guard.js`：

```js
// session 失效（過期/未登入）→ 硬導回計算機（登入畫面 /）。
// 比照 reauth_lock.js / location_block.js 的 reportIfXxx 慣例，供各 fetch wrapper 呼叫。
// reauth_required（PIN 鎖）不在此處理——那不清 session、不該踢出。
let _kicked = false;

export function isSessionExpired(status, data) {
  return status === 401 && !!data &&
    (data.status === 'session_expired' || data.status === 'not_logged_in');
}

// 命中即把使用者導回計算機；_kicked 防同頁多發並行請求造成重複導向。
// 讀 globalThis.window：瀏覽器有、node 測試環境無（可注入 stub）。
export function reportIfSessionExpired(status, data) {
  if (_kicked) return;
  if (isSessionExpired(status, data)) {
    _kicked = true;
    const w = globalThis.window;
    if (w && w.location) w.location.href = '/';
  }
}

// 測試用：重置踢出旗標。
export function __resetForTests() { _kicked = false; }
```

- [ ] **Step 4: Run test to verify it passes**

Run: `node --test tests/js/session_guard.test.mjs`
Expected: PASS（4 tests）

- [ ] **Step 5: 接進 6 個 fetch wrapper**

對以下 6 個檔各做兩處編輯（錨為既有 `reauth_lock.js` import 與 `reportIfReauthRequired(...)` 呼叫）：
`app/static/js/mb_util.js`、`admin_api.js`、`reports_api.js`、`periods_api.js`、`reconcile_api.js`、`expenses_api.js`。

先 grep 確認每檔的錨行：

```bash
grep -n "reportIfReauthRequired" app/static/js/mb_util.js app/static/js/admin_api.js app/static/js/reports_api.js app/static/js/periods_api.js app/static/js/reconcile_api.js app/static/js/expenses_api.js
```

每檔（1）在既有 `import { reportIfReauthRequired } from './reauth_lock.js';` 下一行加：

```js
import { reportIfSessionExpired } from './session_guard.js';
```

每檔（2）在既有呼叫 `reportIfReauthRequired(<statusVar>, <dataVar>);` 下一行加同參數呼叫：

```js
reportIfSessionExpired(<statusVar>, <dataVar>);
```

`<statusVar>`/`<dataVar>` 沿用該檔既有變數名（例如 `admin_api.js` 是 `res.status`, `data`）。以 `admin_api.js` 為例，第 12–13 行

```js
  reportIfLocationBlocked(res.status, data);
  reportIfReauthRequired(res.status, data);
```

改為

```js
  reportIfLocationBlocked(res.status, data);
  reportIfReauthRequired(res.status, data);
  reportIfSessionExpired(res.status, data);
```

其餘 5 檔比照——在該檔 `reportIfReauthRequired(...)` 之後、用同一組參數變數加一行 `reportIfSessionExpired(...)`，並補 import。

- [ ] **Step 6: bump SW 快取**

`app/static/sw.js:10`：`const CACHE_NAME = 'calc-v91';` → `const CACHE_NAME = 'calc-v92';`

- [ ] **Step 7: 全前端測試 + 語法檢查**

Run: `node --test tests/js/*.mjs`
Expected: 全綠（原 82 + 新 4 = 86）

Run: `for f in session_guard mb_util admin_api reports_api periods_api reconcile_api expenses_api; do node --check app/static/js/$f.js || echo "SYNTAX FAIL $f"; done`
Expected: 無 SYNTAX FAIL

- [ ] **Step 8: 確認 import 完整（6 檔皆有新 import + 呼叫）**

Run: `grep -c "reportIfSessionExpired" app/static/js/mb_util.js app/static/js/admin_api.js app/static/js/reports_api.js app/static/js/periods_api.js app/static/js/reconcile_api.js app/static/js/expenses_api.js`
Expected: 每檔皆 `2`（import 1 + 呼叫 1）

- [ ] **Step 9: Commit**

```bash
git add app/static/js/session_guard.js tests/js/session_guard.test.mjs \
  app/static/js/mb_util.js app/static/js/admin_api.js app/static/js/reports_api.js \
  app/static/js/periods_api.js app/static/js/reconcile_api.js app/static/js/expenses_api.js \
  app/static/sw.js
git commit -m "feat(auth): session 過期/未登入時前端直接導回計算機 + bump SW calc-v92"
```

---

### Task 2: 交班/結班二次確認 + 移除取消上一次（手機 + 桌面）（特性 A）

**Files:**
- Modify: `app/static/js/manager_audit_mobile.js`（`wireActionBar`：加 import wkConfirm、交班/結班前置確認、移除 undo handler）
- Modify: `app/static/js/manager_app.js:107`（移除 `#mb-ab-undo` 按鈕 markup）
- Modify: `app/static/js/admin_audit.js`（加 import wkConfirm、`#au-shift`/`#au-day` 前置確認、移除 `#au-undo` markup + handler）
- Modify: `app/static/sw.js:10`（`CACHE_NAME` `calc-v92`→`calc-v93`）

**Interfaces:**
- Consumes: `wkConfirm(...)`（Task 常數，來自 `wk_modal.js`）、`api.auditHandover(type, storeId)`（既有）。
- Produces: 無新 export；`wireActionBar` / `actionBar` 簽章不變。
- 註：本任務為 DOM/modal 副作用，無新增 node 測試（比照 `capture.js` 慣例）；靠手動 QA + 最終 review 把關。後端 `auditHandover` 既有測試不受影響。

- [ ] **Step 1: 手機 — manager_audit_mobile.js 加 import wkConfirm**

在既有 import 區塊尾（`app/static/js/manager_audit_mobile.js`，第 9 行 `import { openImageLightbox } from './lightbox.js';` 之後）加：

```js
import { wkConfirm } from './wk_modal.js';
```

- [ ] **Step 2: 手機 — wireActionBar 交班/結班前置確認 + 移除 undo**

把 `manager_audit_mobile.js` 現有 `wireActionBar`（約 184–201 行）：

```js
export function wireActionBar(barEl, { onSubtotalChange } = {}) {
  const err = barEl.querySelector('#mb-ab-err');
  const doClose = async (type) => {
    err.textContent = '';
    const { status, data } = await api.auditHandover(type, SID);
    err.textContent = status === 200 ? `已${type === 'day' ? '結班' : '交班'}（${data.count} 筆）` : '沒有可歸班的單據';
    if (status === 200 && onSubtotalChange) refreshSubtotal(onSubtotalChange);
  };
  barEl.querySelector('#mb-ab-shift').addEventListener('click', () => doClose('shift'));
  barEl.querySelector('#mb-ab-day').addEventListener('click', () => doClose('day'));
  barEl.querySelector('#mb-ab-undo').addEventListener('click', async () => {
    err.textContent = '';
    const { status, data } = await api.auditUndo(SID);
    err.textContent = status === 200 ? `已取消，退回 ${data.reopened} 筆` : '沒有可取消的交班';
    if (status === 200 && onSubtotalChange) refreshSubtotal(onSubtotalChange);
  });
  if (onSubtotalChange) refreshSubtotal(onSubtotalChange);
}
```

改為：

```js
export function wireActionBar(barEl, { onSubtotalChange } = {}) {
  const err = barEl.querySelector('#mb-ab-err');
  const doClose = async (type) => {
    const ok = await wkConfirm(type === 'day'
      ? { title: '確定要結班？', desc: '將結束今日營業班次並歸班。' }
      : { title: '確定要交班？', desc: '將把本班未歸班的單據歸為此交班。' });
    if (!ok) return;
    err.textContent = '';
    const { status, data } = await api.auditHandover(type, SID);
    err.textContent = status === 200 ? `已${type === 'day' ? '結班' : '交班'}（${data.count} 筆）` : '沒有可歸班的單據';
    if (status === 200 && onSubtotalChange) refreshSubtotal(onSubtotalChange);
  };
  barEl.querySelector('#mb-ab-shift').addEventListener('click', () => doClose('shift'));
  barEl.querySelector('#mb-ab-day').addEventListener('click', () => doClose('day'));
  if (onSubtotalChange) refreshSubtotal(onSubtotalChange);
}
```

（移除整段 `#mb-ab-undo` 事件監聽。）

- [ ] **Step 3: 手機 — 移除 markup 中的 undo 按鈕**

`app/static/js/manager_app.js:107` 移除該行：

```js
      <button class="mb-ab-btn mb-ab-secondary" id="mb-ab-undo" type="button">取消上一次</button>
```

（保留上方 `#mb-ab-shift`、`#mb-ab-day` 兩顆與外層 `<div class="mb-ab-btns">`。）

- [ ] **Step 4: 桌面 — admin_audit.js 加 import wkConfirm**

在 `app/static/js/admin_audit.js` import 區塊尾（第 6 行 `import { openImageLightbox } from './lightbox.js';` 之後）加：

```js
import { wkConfirm } from './wk_modal.js';
```

- [ ] **Step 5: 桌面 — actionBar 前置確認 + 移除 undo markup 與 handler**

把 `admin_audit.js` 的 `actionBar`（265–294 行）：markup 移除 `#au-undo` 那行、`doClose` 前置確認、移除 `#au-undo` handler 區塊。

markup（268–273 行）改為（刪掉 `#au-undo` 那行）：

```js
  bar.innerHTML = `
    <button class="wk-btn wk-btn-primary" id="au-shift" type="button">交班</button>
    <button class="wk-btn wk-btn-primary" id="au-day" type="button">結班</button>
    <span class="au-subtotal" id="au-subtotal"></span>
    <span class="pd-row-err" id="au-bar-err"></span>`;
```

`doClose` + 監聽（275–289 行）改為：

```js
  const doClose = async (type) => {
    const ok = await wkConfirm(type === 'day'
      ? { title: '確定要結班？', desc: '將結束今日營業班次並歸班。' }
      : { title: '確定要交班？', desc: '將把本班未歸班的單據歸為此交班。' });
    if (!ok) return;
    barErr.textContent = '';
    const { status, data } = await api.auditHandover(type, sid);
    barErr.textContent = status === 200
      ? `已${type === 'day' ? '結班' : '交班'}（${data.count} 筆）` : '沒有可歸班的單據';
    if (status === 200) refreshSubtotal(body, sid);
  };
  bar.querySelector('#au-shift').addEventListener('click', () => doClose('shift'));
  bar.querySelector('#au-day').addEventListener('click', () => doClose('day'));
```

（移除整段 `bar.querySelector('#au-undo')...` 事件監聽；保留其後的 `refreshSubtotal(body, sid); return bar;`。）

- [ ] **Step 6: bump SW 快取**

`app/static/sw.js:10`：`const CACHE_NAME = 'calc-v92';` → `const CACHE_NAME = 'calc-v93';`

- [ ] **Step 7: 語法檢查 + 確認 undo 已清、確認鍵已接**

Run: `node --check app/static/js/manager_audit_mobile.js && node --check app/static/js/manager_app.js && node --check app/static/js/admin_audit.js && echo SYNTAX_OK`
Expected: `SYNTAX_OK`

Run: `grep -rn "mb-ab-undo\|au-undo\|取消上一次" app/static/js/`
Expected: 無輸出（UI 入口全清；`api.auditUndo` 定義在 admin_api.js 保留、不在此 grep 命中）

Run: `grep -c "wkConfirm" app/static/js/manager_audit_mobile.js app/static/js/admin_audit.js`
Expected: 每檔 ≥ 2（import 1 + 呼叫 1）

- [ ] **Step 8: 全前端測試**

Run: `node --test tests/js/*.mjs`
Expected: 全綠（86 不變——本任務未加測試）

- [ ] **Step 9: Commit**

```bash
git add app/static/js/manager_audit_mobile.js app/static/js/manager_app.js \
  app/static/js/admin_audit.js app/static/sw.js
git commit -m "feat(audit): 交班/結班改二次確認 + 移除「取消上一次」按鍵（手機+桌面）+ bump SW calc-v93"
```

---

## Self-Review

**1. Spec coverage：**
- 特性 A（交班/結班確認 + 移除 undo，手機+桌面）→ Task 2 ✅（手機 Step 1–3、桌面 Step 4–5）。
- 特性 B（session 過期踢回計算機，6 wrapper）→ Task 1 ✅。
- 後端 undo 保留 → 兩任務皆不碰 `/audit/handover/undo` 與 `api.auditUndo`（Task 2 只刪 UI）✅。
- reauth_required 不動 → Task 1 `isSessionExpired` 明確排除 `reauth_required`，且不改 `reportIfReauthRequired` ✅。
- bump SW → Task 1 v91→v92、Task 2 v92→v93 ✅（各 frontend commit 皆自帶 bump）。
- 測試策略：B node TDD（Task 1）、A 手動 QA（Task 2 已註明）✅。

**2. Placeholder scan：** 無 TBD/TODO；code step 皆含完整程式碼。Step 5（Task 1）的 `<statusVar>/<dataVar>` 非佔位——已明述沿用各檔既有變數名並給 admin_api.js 實例；錨為精確字串 `reportIfReauthRequired`。✅

**3. Type consistency：** `isSessionExpired(status,data)→bool`、`reportIfSessionExpired(status,data)→void`、`__resetForTests()→void`、`wkConfirm({title,desc})→Promise<boolean>`、`api.auditHandover(type, sid|SID)`——全一致。`_kicked` flag 名一致。SW `calc-v91→v92→v93` 連號一致。✅
