# 經理稽核可查不同天（重用主管總表查詢）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 讓經理（super_admin）稽核畫面選定店後，改用主管「總表查詢」的日期選擇器 + 班別分組唯讀明細（可查任一營業日的已交班資料、含歷程），取代現行寫死最新一天的簡化表；無交接班/編輯。

**Architecture:** 純前端，改動集中在 `app/static/js/admin_audit.js` 一個檔。`renderAuditReadonly` 的「選定店」分支不再自組表，改委派同檔既有的 `renderSummary(body, sid)`（傳 `sid = storeId`）。因此不再被引用的 `readonlyRowHtml` 移除。後端未動（三個端點對 super_admin 已授權）。

**Tech Stack:** 前端 ES module；`node --test tests/js/*.mjs`；PWA service worker 快取 `app/static/sw.js`。

## Global Constraints

- 動到 `app/static/*` 的 js/css **同 commit bump `app/static/sw.js` 的 `CACHE_NAME`**：本任務 `calc-v93`→`calc-v94`。
- 後端不改（`/audit/summary-dates`、`/audit/by-date`、`/expenses/<id>/logs` 對 super_admin 已授權）。
- 經理維持唯讀：不得引入任何交班/結班/打勾/編輯入口。
- `renderSummary(body, sid, dateStr)` 實作**不改**；經理傳 `sid = storeId`。

---

### Task 1: 經理選店分支改委派 renderSummary + 移除死碼 readonlyRowHtml

**Files:**
- Modify: `app/static/js/admin_audit.js`（`renderAuditReadonly` 選定店分支；移除 `readonlyRowHtml`）
- Modify: `app/static/sw.js:10`（`CACHE_NAME` `calc-v93`→`calc-v94`）

**Interfaces:**
- Consumes: 同檔 `renderSummary(body, sid, dateStr)`（函式宣告，已 hoisted，可於 `renderAuditReadonly` 內直接呼叫）、`pickStore(id)`、`escapeHtml`。
- Produces: 無新 export；`renderAudit(container, identity, storeId, stores)` 簽章不變。
- 註：DOM 呈現改動，無新增 node 自動測試（比照 `admin_audit.js` 既有慣例）；靠手動 QA + review。

- [ ] **Step 1: 改寫 renderAuditReadonly 的「選定店」分支**

在 `app/static/js/admin_audit.js` 找到 `renderAuditReadonly` 內 `if (storeId == null) { ... return; }` **之後**的選定店段落（現況約 101–126 行）：

```js
  container.innerHTML = `${toolbar}<div class="wk-page-body"><div class="wk-empty">載入中…</div></div>`;
  const storeCode = scopeLabel;
  const { data: dd } = await api.auditSummaryDates(storeId);
  const dates = (dd && dd.dates) || [];
  const today = dates[0] || '';
  const { data } = today ? await api.auditByDate(storeId, today) : { data: { shifts: [] } };
  const shifts = data.shifts || [];
  const rows = shifts.map((sh) => `
    <tr class="wk-day-head"><td colspan="5">${escapeHtml(shiftLabel(sh))}　小計 ${formatMoney(sh.subtotal)}（${sh.count} 筆）</td></tr>
    ${sh.items.map((e) => readonlyRowHtml(e, storeCode)).join('')}`).join('');

  const pageBody = container.querySelector('.wk-page-body');
  pageBody.innerHTML = `
    <div class="wk-audit-back-bar">
      <button class="wk-btn wk-btn-secondary" id="au-ro-back" type="button">‹ 返回全部門市</button>
      <span class="wk-filter-label">目前檢視　<span class="wk-store-tag">${escapeHtml(storeCode)}</span></span>
    </div>
    <div class="wk-card"><div class="table-wrap">
      <table class="wk-audit-table"><thead><tr>
        <th>單據</th><th>店別</th><th>分類</th><th class="num-h">金額</th><th>稽核狀態</th>
      </tr></thead><tbody>${rows || '<tr><td colspan="5" class="wk-empty">目前沒有單據</td></tr>'}</tbody></table>
    </div></div>`;
  pageBody.querySelector('#au-ro-back').addEventListener('click', () => pickStore(null));
  pageBody.querySelectorAll('.au-thumb').forEach((img) =>
    img.addEventListener('click', () => openImageLightbox(img.dataset.zoom)));
}
```

整段改為：

```js
  container.innerHTML = `${toolbar}<div class="wk-page-body"><div class="wk-empty">載入中…</div></div>`;
  const storeCode = scopeLabel;
  const pageBody = container.querySelector('.wk-page-body');
  pageBody.innerHTML = `
    <div class="wk-audit-back-bar">
      <button class="wk-btn wk-btn-secondary" id="au-ro-back" type="button">‹ 返回全部門市</button>
      <span class="wk-filter-label">目前檢視　<span class="wk-store-tag">${escapeHtml(storeCode)}</span></span>
    </div>
    <div id="au-ro-summary"></div>`;
  pageBody.querySelector('#au-ro-back').addEventListener('click', () => pickStore(null));
  // 經理選定店後＝主管「總表查詢」唯讀體驗（日期選擇器 + 班別分組明細 + 歷程），無交接班/編輯。
  await renderSummary(pageBody.querySelector('#au-ro-summary'), storeId);
}
```

（`renderSummary` 自行取日期清單、渲染日期選擇器與班別明細、掛歷程與縮圖 lightbox，故此處不再手動 `auditSummaryDates`/`auditByDate`/組表/掛 au-thumb。`storeCode` 仍用於 back-bar 標籤。）

- [ ] **Step 2: 移除死碼 readonlyRowHtml**

Step 1 後 `readonlyRowHtml` 不再被任何地方引用。先確認：

```bash
grep -rn "readonlyRowHtml" app/static/js/
```
Expected：只剩其**定義**那一處（`function readonlyRowHtml(...)`），無其他呼叫點。

刪除整個 `readonlyRowHtml` 函式定義（現況約 45–71 行，`function readonlyRowHtml(e, storeCode) { ... }` 連同其上方那段註解若專屬它亦一併清；`shiftLabel` 上方的區塊註解「經理（super_admin）唯讀 render …」保留或按語意微調，但不要動到其他函式）。

- [ ] **Step 3: bump SW 快取**

`app/static/sw.js:10`：`const CACHE_NAME = 'calc-v93';` → `const CACHE_NAME = 'calc-v94';`

- [ ] **Step 4: 語法檢查 + 死碼確認 + 無寫入入口確認**

Run: `node --check app/static/js/admin_audit.js && echo SYNTAX_OK`
Expected: `SYNTAX_OK`

Run: `grep -rn "readonlyRowHtml" app/static/js/`
Expected: 無輸出（定義已刪、無殘留引用）

Run: `grep -n "renderSummary(pageBody" app/static/js/admin_audit.js`
Expected: 命中 Step 1 新增的呼叫（確認委派已接上）

- [ ] **Step 5: 全前端測試**

Run: `node --test tests/js/*.mjs`
Expected: 86 綠（本任務未加測試，確認未破壞既有）

- [ ] **Step 6: Commit**

```bash
git add app/static/js/admin_audit.js app/static/sw.js
git commit -m "feat(audit): 經理稽核可查不同天已交班資料（重用主管總表查詢, 唯讀無交接班）+ bump SW calc-v94"
```

---

## Self-Review

**1. Spec coverage：**
- 經理可查不同天 + 看已交班資料（重用主管總表查詢的日期選擇器 + 班別明細）→ Task 1 Step 1 ✅。
- 唯讀、無交接班 → 委派 `renderSummary`（本就唯讀、無交班/結班/打勾）；未引入任何寫入入口 ✅（Step 4 grep 佐證面向 readonly）。
- 後端不動 → 本 plan 只碰前端兩檔 ✅。
- 死碼清理 → Step 2 移除 `readonlyRowHtml` ✅。
- bump SW → Step 3 v93→v94 ✅。

**2. Placeholder scan：** 無 TBD/TODO；Step 1/2 皆含完整改前/改後碼與精確 grep。✅

**3. Type consistency：** `renderSummary(body, sid, dateStr)` 呼叫用 `(pageBody.querySelector('#au-ro-summary'), storeId)`——sid=storeId 型別一致；`renderAudit`/`renderAuditReadonly` 簽章不變；`CACHE_NAME` v93→v94 連號一致。✅
