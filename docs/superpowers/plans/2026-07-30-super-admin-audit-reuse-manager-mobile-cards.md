# 經理手機稽核改用主管手機卡片版 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 經理（super_admin）手機稽核改用主管手機的卡片版 `renderAuditPane`（待稽核＋總表查詢），參數化為唯讀、鎖抬頭選的店、無交班/結班——與主管手機一模一樣且免橫拉。

**Architecture:** 純前端。把 `manager_audit_mobile.js` 的模組級 `SID` 常數改為 `sid` 參數、`renderAuditPane` 加 `sid`/`readOnly` 選項並貫穿 renderPending/renderSummary/cardHtml/wireCards/overdueHtml/refreshSubtotal/wireActionBar；主管路徑（sid=undefined、readOnly=false 預設）完全不變。`super_app.js` 經理 audit pane 改呼叫 `renderAuditPane(el, { sid: storeId, readOnly: true })`（未選店則提示選店），不掛 action bar。

**Tech Stack:** 前端 ES module；`node --test tests/js/*.mjs`；PWA `app/static/sw.js`。

## Global Constraints

- 動 `app/static/*` 必同 commit bump `app/static/sw.js` CACHE_NAME：本任務 `calc-v96`→`calc-v97`。
- **主管手機稽核（`manager_app.js` 呼叫、sid=undefined、readOnly=false）行為與外觀完全不變**（卡片可編輯、打勾、交班/結班二次確認）。
- **經理唯讀不變式**：readOnly 路徑不得產生 `<select>`/`<input data-f>`/「打勾」鈕，不掛 `auditEdit`/`auditCheck`，且經理不掛 `wireActionBar`（無 `auditHandover`）。
- 後端不動。
- 經理桌面（admin.js→admin_audit.js）不在本任務範圍、不要動。

---

### Task 1: 參數化 manager_audit_mobile.js（sid+readOnly）+ super_app.js 改用卡片版

**Files:**
- Modify: `app/static/js/manager_audit_mobile.js`
- Modify: `app/static/js/super_app.js`
- Modify: `app/static/sw.js:10`（`calc-v96`→`calc-v97`）

**Interfaces:**
- Produces:
  - `renderAuditPane(container, { onSubtotalChange, sid = undefined, readOnly = false } = {})`
  - `wireActionBar(barEl, { onSubtotalChange, sid = undefined } = {})`
  - 內部 `renderPending(body, onSubtotalChange, sid, readOnly)`、`renderSummary(body, dateStr, sid)`、`cardHtml(e, tree, readOnly)`、`wireCards(body, onSubtotalChange, sid, readOnly)`、`overdueHtml(sid)`、`refreshSubtotal(onSubtotalChange, sid)`。
- Consumes（super_app.js）：`renderAuditPane`（改 import 來源）。
- 註：DOM 呈現改動，無新增 node 自動測試（比照 manager_audit_mobile.js/super_app.js 慣例）；靠手動 QA + review。

- [ ] **Step 1: manager_audit_mobile.js — 移除 SID const、renderAuditPane 加 sid/readOnly**

把第 12 行 `const SID = undefined; // 主管鎖本店，後端用本店` **整行刪除**。

把 `renderAuditPane`（14–30 行）：

```js
export async function renderAuditPane(container, { onSubtotalChange } = {}) {
```
簽章改為：
```js
export async function renderAuditPane(container, { onSubtotalChange, sid = undefined, readOnly = false } = {}) {
```
並把其內 `setSub` 的兩行：
```js
    if (name === 'pending') renderPending(body, onSubtotalChange);
    else renderSummary(body);                    // Task 3 提供
```
改為：
```js
    if (name === 'pending') renderPending(body, onSubtotalChange, sid, readOnly);
    else renderSummary(body, undefined, sid);
```

- [ ] **Step 2: manager_audit_mobile.js — renderSummary 吃 sid**

把 `renderSummary`（56–75 行）簽章 `async function renderSummary(body, dateStr) {` 改為 `async function renderSummary(body, dateStr, sid) {`；把內部兩處 `SID` 改 `sid`：`api.auditSummaryDates(SID)`→`api.auditSummaryDates(sid)`、`api.auditByDate(SID, sel)`→`api.auditByDate(sid, sel)`；把日期 change 遞迴呼叫 `renderSummary(body, ev.target.value)` 改為 `renderSummary(body, ev.target.value, sid)`。

- [ ] **Step 3: manager_audit_mobile.js — overdueHtml 吃 sid**

把 `overdueHtml`（77–85 行）簽章 `async function overdueHtml() {` 改為 `async function overdueHtml(sid) {`；內部 `api.auditOverdue(SID)`→`api.auditOverdue(sid)`。

- [ ] **Step 4: manager_audit_mobile.js — renderPending 加 sid/readOnly**

把 `renderPending`（87–104 行）：

```js
async function renderPending(body, onSubtotalChange) {
  body.innerHTML = '<div class="mb-empty-state" style="display:block">載入中…</div>';
  const [{ data }, banner] = await Promise.all([api.auditPending(SID), overdueHtml()]);
  const { data: catData } = await listCategories().catch(() => ({ data: {} }));
  const tree = (catData && catData.categories) || [];
  const groups = (data && data.groups) || [];
  if (!groups.length) {
    body.innerHTML = banner + '<div class="mb-empty-state" style="display:block">沒有待稽核單據</div>';
    if (onSubtotalChange) refreshSubtotal(onSubtotalChange);
    return;
  }
  body.innerHTML = banner + groups.map((g) => `
    <div class="mb-day-head"><span class="d">${escapeHtml(g.business_date)}</span>
      <span class="sum">日小計 <b class="num">${formatMoney(g.subtotal)}</b></span></div>
    <div class="mb-cardlist">${g.items.map((e) => cardHtml(e, tree)).join('')}</div>`).join('');
  wireCards(body, onSubtotalChange);
  if (onSubtotalChange) refreshSubtotal(onSubtotalChange);
}
```

改為：

```js
async function renderPending(body, onSubtotalChange, sid, readOnly = false) {
  body.innerHTML = '<div class="mb-empty-state" style="display:block">載入中…</div>';
  const [{ data }, banner] = await Promise.all([api.auditPending(sid), overdueHtml(sid)]);
  const tree = readOnly ? [] : (((await listCategories().catch(() => ({ data: {} }))).data || {}).categories || []);
  const groups = (data && data.groups) || [];
  if (!groups.length) {
    body.innerHTML = banner + '<div class="mb-empty-state" style="display:block">沒有待稽核單據</div>';
    if (onSubtotalChange) refreshSubtotal(onSubtotalChange, sid);
    return;
  }
  body.innerHTML = banner + groups.map((g) => `
    <div class="mb-day-head"><span class="d">${escapeHtml(g.business_date)}</span>
      <span class="sum">日小計 <b class="num">${formatMoney(g.subtotal)}</b></span></div>
    <div class="mb-cardlist">${g.items.map((e) => cardHtml(e, tree, readOnly)).join('')}</div>`).join('');
  wireCards(body, onSubtotalChange, sid, readOnly);
  if (onSubtotalChange) refreshSubtotal(onSubtotalChange, sid);
}
```

- [ ] **Step 5: manager_audit_mobile.js — cardHtml 加 readOnly 分支**

把 `cardHtml`（106–131 行）整個函式改為：

```js
function cardHtml(e, tree, readOnly = false) {
  const thumb = e.thumb_url
    ? `<img src="${e.thumb_url}" loading="lazy" class="mb-au-thumb au-thumb" data-zoom="${e.image_url || ''}" alt="收據">`
    : '<span class="mb-au-thumb none">—</span>';
  const reject = e.is_rejected
    ? `<div class="mb-au-flag"><span>會計退回：${escapeHtml(e.reject_reason || '')}</span></div>` : '';
  const mgrEdit = e.is_modified_by_manager ? ' <span class="chip chip-warn">主管改</span>' : '';
  const fields = readOnly
    ? `<div class="mb-au-fields">
      <div class="mb-au-field"><label>分類</label><span class="mb-au-ro-val">${escapeHtml(e.category_name || '未分類')}</span></div>
      <div class="mb-au-field"><label>金額${mgrEdit}</label><span class="mb-au-ro-val num">${escapeHtml(String(e.amount ?? ''))}</span></div>
      <div class="mb-au-field full"><label>備註</label><span class="mb-au-ro-val">${escapeHtml(e.note || '')}</span></div>
    </div>`
    : `<div class="mb-au-fields">
      <div class="mb-au-field"><label>分類</label><select data-f="category">${categoryOptionsHtml(tree, e.category_id)}</select></div>
      <div class="mb-au-field"><label>金額${mgrEdit}</label><input class="amt num" inputmode="decimal" data-f="amount" value="${e.amount ?? ''}"></div>
      <div class="mb-au-field full"><label>備註</label><input data-f="note" maxlength="200" placeholder="備註（可留空）" value="${escapeHtml(e.note || '')}"></div>
    </div>`;
  const checkBtn = readOnly
    ? ''
    : '<button class="mb-au-check" data-act="check" type="button">✓ 打勾</button><div class="mb-au-err" data-f="err"></div>';
  return `<article class="mb-au-card" data-id="${e.id}">
    <div class="mb-au-top">
      ${thumb}
      <div class="mb-au-meta"><div class="mb-au-docno">${escapeHtml(e.doc_no || `#${e.id}`)}</div>
        <div class="mb-au-byline">${escapeHtml(e.created_by_name || '')} · ${formatDateTimeTW(e.created_at)}</div></div>
    </div>
    ${reject}
    <div class="mb-au-summary">${escapeHtml(e.summary || '')}${e.is_no_receipt ? ' <span class="au-mod">無單據</span>' : ''}</div>
    ${fields}
    <div class="mb-au-light">${lightLabel(e.light)}</div>
    ${e.has_audit_log ? '<button class="mb-au-hist-toggle" data-act="hist" type="button">▶ 歷程</button><div class="mb-au-hist" hidden></div>' : ''}
    ${checkBtn}
  </article>`;
}
```

（主管 `readOnly=false` 分支輸出與原本等價。）

- [ ] **Step 6: manager_audit_mobile.js — wireCards 加 sid/readOnly（唯讀只掛縮圖+歷程）**

把 `wireCards`（133–175 行）整個函式改為：

```js
function wireCards(body, onSubtotalChange, sid, readOnly = false) {
  body.querySelectorAll('.mb-au-card').forEach((card) => {
    const id = Number(card.dataset.id);
    const thumbEl = card.querySelector('.au-thumb');
    if (thumbEl) thumbEl.addEventListener('click', () => openImageLightbox(thumbEl.dataset.zoom));
    const histBtn = card.querySelector('[data-act="hist"]');
    if (histBtn) histBtn.addEventListener('click', async () => {
      const box = card.querySelector('.mb-au-hist');
      if (!box.hidden) { box.hidden = true; return; }
      box.hidden = false; box.textContent = '載入中…';
      try { const { data } = await api.expenseLogs(id);
        box.innerHTML = renderTrailRows(data.logs);
      } catch { box.textContent = '歷程載入失敗'; }
    });
    if (readOnly) return;                          // 經理唯讀：只看縮圖/歷程，不掛編輯/打勾
    const err = card.querySelector('[data-f="err"]');
    const cat = card.querySelector('[data-f="category"]');
    const note = card.querySelector('[data-f="note"]');
    cat.addEventListener('change', async () => {
      err.textContent = '';
      const categoryId = cat.value === '' ? null : Number(cat.value);
      try { const { status } = await api.auditEdit(id, { category_id: categoryId }, sid);
        if (status !== 200) err.textContent = '分類儲存失敗'; } catch { err.textContent = '分類儲存失敗'; }
    });
    note.addEventListener('change', async () => {
      err.textContent = '';
      try { const { status } = await api.auditEdit(id, { note: note.value }, sid);
        if (status !== 200) err.textContent = '備註儲存失敗'; } catch { err.textContent = '備註儲存失敗'; }
    });
    card.querySelector('[data-act="check"]').addEventListener('click', async () => {
      err.textContent = '';
      const parsed = parseAmountInput(card.querySelector('[data-f="amount"]').value);
      if (!parsed.valid) { err.textContent = '金額格式不正確'; return; }
      const categoryId = cat.value === '' ? null : Number(cat.value);
      try {
        const editRes = await api.auditEdit(id, { amount: parsed.value, category_id: categoryId, note: note.value }, sid);
        if (editRes.status !== 200) { err.textContent = '金額/分類/備註儲存失敗'; return; }
        const { status } = await api.auditCheck(id, sid);
        if (status === 200) { card.remove(); if (onSubtotalChange) refreshSubtotal(onSubtotalChange, sid); }
        else err.textContent = '打勾失敗';
      } catch { err.textContent = '打勾失敗'; }
    });
  });
}
```

- [ ] **Step 7: manager_audit_mobile.js — refreshSubtotal 與 wireActionBar 吃 sid**

`refreshSubtotal`（177–183 行）：簽章 `async function refreshSubtotal(onSubtotalChange) {` 改 `async function refreshSubtotal(onSubtotalChange, sid) {`；內部 `api.auditSummary(SID)`→`api.auditSummary(sid)`。

`wireActionBar`（185–200 行）：簽章 `export function wireActionBar(barEl, { onSubtotalChange } = {}) {` 改 `export function wireActionBar(barEl, { onSubtotalChange, sid = undefined } = {}) {`；內部 `api.auditHandover(type, SID)`→`api.auditHandover(type, sid)`；`refreshSubtotal(onSubtotalChange)` 兩處（doClose 內與結尾）→ `refreshSubtotal(onSubtotalChange, sid)`。

- [ ] **Step 8: 確認 manager_audit_mobile.js 內已無 SID 殘留 + 語法**

Run: `grep -n "SID" app/static/js/manager_audit_mobile.js`
Expected: 無輸出（`SID` 常數與所有引用都改成 `sid` 參數）。

Run: `node --check app/static/js/manager_audit_mobile.js && echo SYNTAX_OK`
Expected: `SYNTAX_OK`

- [ ] **Step 9: super_app.js — 改用卡片版 renderAuditPane**

`app/static/js/super_app.js` 第 8 行 import：

```js
import { renderAudit } from './admin_audit.js';
```
改為：
```js
import { renderAuditPane } from './manager_audit_mobile.js';
```

audit pane（69–72 行）：

```js
    if (name === 'audit') {
      el.innerHTML = '<div class="mb-admin-embed"></div>';
      renderAudit(el.querySelector('.mb-admin-embed'), identity, state.storeId, state.stores);
    } else if (name === 'month') {
```
改為：
```js
    if (name === 'audit') {
      if (state.storeId == null) {
        el.innerHTML = '<div class="mb-empty-state" style="display:block">請先在上方選擇門市，再檢視稽核。</div>';
      } else {
        renderAuditPane(el, { sid: state.storeId, readOnly: true });   // 經理＝主管手機卡片版，唯讀、無交接班
      }
    } else if (name === 'month') {
```

- [ ] **Step 10: super_app.js — 更新過時註解（非必要但避免誤導）**

- 第 3 行「稽核唯讀/帳號/裝置/操作記錄重用經理電腦版 render 包 .mb-admin-embed；」→ 改為「帳號/裝置/操作記錄重用經理電腦版 render 包 .mb-admin-embed；稽核用主管手機卡片版 renderAuditPane（唯讀）；」
- 第 111–112 行「// renderAudit 唯讀分支的 pickStore() 也是對 #ap-store dispatch change → 走這裡。」→ 改為「// 稽核/月結吃抬頭選店 state.storeId。」（移除已不存在的 renderAudit pickStore 描述）

- [ ] **Step 11: bump SW 快取**

`app/static/sw.js:10`：`const CACHE_NAME = 'calc-v96';` → `const CACHE_NAME = 'calc-v97';`

- [ ] **Step 12: 語法 + 接線確認 + 全前端測試**

Run: `node --check app/static/js/super_app.js && echo SYNTAX_OK`
Expected: `SYNTAX_OK`

Run: `grep -n "renderAuditPane\|renderAudit\b" app/static/js/super_app.js`
Expected: 命中 import 與 audit pane 呼叫 `renderAuditPane`；**不再**出現 `renderAudit(` 舊呼叫。

Run: `node --test tests/js/*.mjs`
Expected: 86 綠。

- [ ] **Step 13: 手動驗證（啟本機 server，可行則做）**

啟：`FLASK_APP=wsgi.py SECRET_KEY=dev E2E_LOGIN_BYPASS=true .venv/bin/python -m flask run --port 5001`
經理（super_admin，觸控/窄視窗走 super_app）→ 稽核 → 抬頭選店 → 卡片版待稽核/總表查詢、無 select/input/打勾/交班結班、可展歷程、免橫拉；未選店顯示提示。主管（manager）→ 稽核卡片仍可編輯/打勾、action bar 交班/結班二次確認不變。

- [ ] **Step 14: Commit**

```bash
git add app/static/js/manager_audit_mobile.js app/static/js/super_app.js app/static/sw.js
git commit -m "feat(audit): 經理手機稽核改用主管手機卡片版（唯讀、無交接班、免橫拉）+ bump SW calc-v97"
```

---

## Self-Review

**1. Spec coverage：**
- 經理手機稽核＝主管手機卡片版（待稽核+總表查詢）→ Step 9 委派 `renderAuditPane` ✅。
- 唯讀（無 select/input/打勾）→ Step 5 cardHtml readOnly + Step 6 wireCards readOnly return ✅。
- 無交班/結班 → super_app 不呼叫 `wireActionBar` ✅。
- 鎖抬頭選的店 → `sid: state.storeId`；未選店提示 → Step 9 guard ✅。
- 主管零回歸 → sid=undefined/readOnly=false 預設、主管 caller 不變 ✅。
- 免橫拉 → 卡片版無寬表 ✅。
- bump SW → Step 11 v96→v97 ✅。

**2. Placeholder scan：** 無 TBD/TODO；每個 code step 皆含完整改前/改後與精確 grep。✅

**3. Type consistency：** `renderAuditPane(container,{onSubtotalChange,sid,readOnly})`、`renderPending(body,onSubtotalChange,sid,readOnly)`、`renderSummary(body,dateStr,sid)`、`cardHtml(e,tree,readOnly)`、`wireCards(body,onSubtotalChange,sid,readOnly)`、`overdueHtml(sid)`、`refreshSubtotal(onSubtotalChange,sid)`、`wireActionBar(barEl,{onSubtotalChange,sid})`——簽章與呼叫端一致；SID 常數移除後全檔無殘留（Step 8 grep）；`CACHE_NAME` v96→v97 連號。✅
