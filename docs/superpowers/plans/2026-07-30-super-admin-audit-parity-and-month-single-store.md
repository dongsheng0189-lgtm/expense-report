# 經理稽核=主管兩tab版面(唯讀) + 月報表單店免橫拉 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 經理（super_admin）稽核畫面選店後＝主管的「待稽核 / 總表查詢」兩 tab 版面，但整體唯讀、無交班/結班/打勾/編輯；並修好月報表看單間店在經理手機需橫拉才看得到金額。

**Architecture:** 純前端。特性 A 以 `readOnly` 參數把主管既有 `renderPending`/`rowHtml` 參數化（主管行為預設不變），並把 `renderAuditReadonly` 選店分支從單一 `renderSummary` 改為主管式兩 tab（待稽核走 `renderPending(readOnly)`、總表走 `renderSummary`）。特性 B 是一條 scope 在 `.mb-admin-embed` 的單店 CSS 覆寫。後端不動。

**Tech Stack:** 前端 ES module；`node --test tests/js/*.mjs`；PWA `app/static/sw.js`；CSS `app/static/css/app.css`。

## Global Constraints

- 動到 `app/static/*` 的 js/css **同 commit bump `app/static/sw.js` 的 `CACHE_NAME`**：Task 1 `calc-v94`→`calc-v95`；Task 2 `calc-v95`→`calc-v96`。
- 後端不改（`/audit/pending`、`/audit/summary-dates`、`/audit/by-date`、`/expenses/<id>/logs` 對 super_admin 已授權）。
- **主管（`readOnly=false` 預設）行為與外觀完全不變**：仍可編輯分類/金額/備註、打勾、交班/結班二次確認。
- **經理唯讀不變式**：經理路徑不得產生 `<select>`/`<input data-f>`/「打勾」鈕/交班/結班，且不呼叫 `auditEdit`/`auditCheck`/`auditHandover`。
- `renderSummary(body, sid, dateStr)` 實作不改；經理傳 `sid=storeId`。

---

### Task 1: 經理稽核兩 tab 唯讀版面（parameterize renderPending/rowHtml + 重構 renderAuditReadonly 選店分支）

**Files:**
- Modify: `app/static/js/admin_audit.js`（`rowHtml`、`renderPending`、`renderAuditReadonly` 選店分支）
- Modify: `app/static/sw.js:10`（`CACHE_NAME` `calc-v94`→`calc-v95`）

**Interfaces:**
- Consumes: 同檔 `renderSummary(body, sid)`、`pickStore(id)`、`wireRows`、`wireTrails`、`actionBar`、`categoryOptionsHtml`、`lastModTag`、`escapeHtml`、`formatDateTimeTW`、`lightLabel`。
- Produces:
  - `rowHtml(e, tree, readOnly = false)`：`readOnly` 時分類/金額/備註為純文字、末欄無「打勾」鈕（保留退回原因＋歷程）。
  - `renderPending(body, sid, { readOnly = false } = {})`：`readOnly` 時不抓分類、不 `wireRows`、不 append `actionBar`；仍 `wireTrails`。
  - `renderAuditReadonly` 選店分支：back-bar + 主管式兩 tab（待稽核 readOnly / 總表查詢）。
- 註：DOM 呈現改動，無新增 node 自動測試（比照 admin_audit.js 慣例）；靠手動 QA + review。

- [ ] **Step 1: `rowHtml` 加 readOnly 分支**

把 `app/static/js/admin_audit.js` 的 `rowHtml`（現況 253–272 行）：

```js
function rowHtml(e, tree) {
  const thumb = e.thumb_url
    ? `<img src="${e.thumb_url}" loading="lazy" width="48" class="au-thumb" data-zoom="${e.image_url || ''}">`
    : '—';
  return `<tr data-id="${e.id}"${e.is_rejected ? ' class="ap-row-rejected"' : ''}>
    <td class="au-docno">${escapeHtml(e.doc_no || `#${e.id}`)}</td>
    <td>${thumb}</td>
    <td class="au-time">${formatDateTimeTW(e.created_at)}</td>
    <td>${escapeHtml(e.created_by_name || '')}</td>
    <td>${escapeHtml(e.summary || '')}</td>
    <td><select data-f="category">${categoryOptionsHtml(tree, e.category_id)}</select>${lastModTag(e, 'category')}</td>
    <td><input value="${e.amount ?? ''}" inputmode="decimal" data-f="amount" class="wk-input"></td>
    <td><input value="${escapeHtml(e.note || '')}" maxlength="200" placeholder="備註（可留空）" data-f="note" class="wk-input"></td>
    <td>${lightLabel(e.light)}</td>
    <td>
      ${e.is_rejected ? `<div class="ap-reject-reason">會計退回：${escapeHtml(e.reject_reason || '')}</div>` : ''}
      <button class="wk-btn wk-btn-sm wk-btn-primary" data-act="check" type="button">打勾</button>${e.has_audit_log ? `<button class="au-trail-btn" data-trail="${e.id}" type="button">歷程</button>` : ''}<div class="pd-row-err" data-f="err"></div>
    </td>
  </tr>`;
}
```

改為：

```js
function rowHtml(e, tree, readOnly = false) {
  const thumb = e.thumb_url
    ? `<img src="${e.thumb_url}" loading="lazy" width="48" class="au-thumb" data-zoom="${e.image_url || ''}">`
    : '—';
  const catCell = readOnly
    ? escapeHtml(e.category_name || '未分類')
    : `<select data-f="category">${categoryOptionsHtml(tree, e.category_id)}</select>${lastModTag(e, 'category')}`;
  const amtCell = readOnly
    ? escapeHtml(String(e.amount ?? ''))
    : `<input value="${e.amount ?? ''}" inputmode="decimal" data-f="amount" class="wk-input">`;
  const noteCell = readOnly
    ? escapeHtml(e.note || '')
    : `<input value="${escapeHtml(e.note || '')}" maxlength="200" placeholder="備註（可留空）" data-f="note" class="wk-input">`;
  const rejectHtml = e.is_rejected ? `<div class="ap-reject-reason">會計退回：${escapeHtml(e.reject_reason || '')}</div>` : '';
  const trailHtml = e.has_audit_log ? `<button class="au-trail-btn" data-trail="${e.id}" type="button">歷程</button>` : '';
  const actionCell = readOnly
    ? `${rejectHtml}${trailHtml}`
    : `${rejectHtml}<button class="wk-btn wk-btn-sm wk-btn-primary" data-act="check" type="button">打勾</button>${trailHtml}<div class="pd-row-err" data-f="err"></div>`;
  return `<tr data-id="${e.id}"${e.is_rejected ? ' class="ap-row-rejected"' : ''}>
    <td class="au-docno">${escapeHtml(e.doc_no || `#${e.id}`)}</td>
    <td>${thumb}</td>
    <td class="au-time">${formatDateTimeTW(e.created_at)}</td>
    <td>${escapeHtml(e.created_by_name || '')}</td>
    <td>${escapeHtml(e.summary || '')}</td>
    <td>${catCell}</td>
    <td>${amtCell}</td>
    <td>${noteCell}</td>
    <td>${lightLabel(e.light)}</td>
    <td>${actionCell}</td>
  </tr>`;
}
```

（主管 `readOnly=false` 分支輸出與原本逐字等價。）

- [ ] **Step 2: `renderPending` 加 readOnly 參數**

把 `renderPending`（現況 187–213 行）：

```js
async function renderPending(body, sid) {
  body.innerHTML = '載入中…';
  const [{ data }, banner] = await Promise.all([api.auditPending(sid), overdueBannerHtml(sid)]);
  // 分類清單（供下拉）——沿用員工端 /expenses/categories（已掛 location_block 攔截）
  const { data: catData } = await listCategories().catch(() => ({ data: {} }));
  const tree = (catData && catData.categories) || [];
  const groups = (data && data.groups) || [];
  if (!groups.length) {
    body.innerHTML = `${banner}<div class="wk-empty">沒有待稽核單據</div>`;
  } else {
    body.innerHTML = banner + groups.map((g) => `
      <div class="wk-card au-group">
        <div class="wk-card-head au-group-head">${g.business_date}　日小計 ${formatMoney(g.subtotal)}</div>
        <div class="table-wrap">
        <table class="wk-audit-table"><thead><tr>
          <th>單號</th><th>圖</th><th>建立</th><th>建立者</th><th>摘要</th><th>分類</th><th>金額</th><th>備註</th><th>燈</th><th></th>
        </tr></thead><tbody>
        ${g.items.map((e) => rowHtml(e, tree)).join('')}
        </tbody></table>
        </div>
      </div>`).join('');
    wireRows(body, sid);
    wireTrails(body, 10);
  }
  // 交班/結班/取消：交班狀態與待稽核佇列無關，即使清空也需常駐可操作
  body.appendChild(actionBar(sid, body));
}
```

改為：

```js
async function renderPending(body, sid, { readOnly = false } = {}) {
  body.innerHTML = '載入中…';
  const [{ data }, banner] = await Promise.all([api.auditPending(sid), overdueBannerHtml(sid)]);
  // 分類下拉僅可編輯（主管）需要；經理唯讀顯示分類名、不抓清單。
  const tree = readOnly
    ? []
    : (((await listCategories().catch(() => ({ data: {} }))).data || {}).categories || []);
  const groups = (data && data.groups) || [];
  if (!groups.length) {
    body.innerHTML = `${banner}<div class="wk-empty">沒有待稽核單據</div>`;
  } else {
    body.innerHTML = banner + groups.map((g) => `
      <div class="wk-card au-group">
        <div class="wk-card-head au-group-head">${g.business_date}　日小計 ${formatMoney(g.subtotal)}</div>
        <div class="table-wrap">
        <table class="wk-audit-table"><thead><tr>
          <th>單號</th><th>圖</th><th>建立</th><th>建立者</th><th>摘要</th><th>分類</th><th>金額</th><th>備註</th><th>燈</th><th></th>
        </tr></thead><tbody>
        ${g.items.map((e) => rowHtml(e, tree, readOnly)).join('')}
        </tbody></table>
        </div>
      </div>`).join('');
    if (!readOnly) wireRows(body, sid);
    wireTrails(body, 10);
  }
  // 交班/結班 action bar 僅主管可操作；經理唯讀不 append（無交班/結班/即時小計）。
  if (!readOnly) body.appendChild(actionBar(sid, body));
}
```

- [ ] **Step 3: `renderAuditReadonly` 選店分支改主管式兩 tab**

把 `renderAuditReadonly` 選店分支（現況 73–85 行）：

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

改為：

```js
  container.innerHTML = `${toolbar}<div class="wk-page-body"><div class="wk-empty">載入中…</div></div>`;
  const storeCode = scopeLabel;
  const pageBody = container.querySelector('.wk-page-body');
  pageBody.innerHTML = `
    <div class="wk-audit-back-bar">
      <button class="wk-btn wk-btn-secondary" id="au-ro-back" type="button">‹ 返回全部門市</button>
      <span class="wk-filter-label">目前檢視　<span class="wk-store-tag">${escapeHtml(storeCode)}</span></span>
    </div>
    <div class="audit-sub">
      <button class="ap-tab active" id="au-ro-tab-pending" type="button">待稽核</button>
      <button class="ap-tab" id="au-ro-tab-summary" type="button">總表查詢</button>
    </div>
    <div id="au-ro-tabbody"></div>`;
  pageBody.querySelector('#au-ro-back').addEventListener('click', () => pickStore(null));
  // 經理稽核＝主管兩 tab 版面但唯讀、無交接班：待稽核(唯讀) + 總表查詢(唯讀)。
  const tbody = pageBody.querySelector('#au-ro-tabbody');
  const tabP = pageBody.querySelector('#au-ro-tab-pending');
  const tabS = pageBody.querySelector('#au-ro-tab-summary');
  const setActive = (el) => { [tabP, tabS].forEach((b) => b.classList.remove('active')); el.classList.add('active'); };
  tabP.addEventListener('click', () => { setActive(tabP); renderPending(tbody, storeId, { readOnly: true }); });
  tabS.addEventListener('click', () => { setActive(tabS); renderSummary(tbody, storeId); });
  setActive(tabP);
  renderPending(tbody, storeId, { readOnly: true });
}
```

- [ ] **Step 4: bump SW 快取**

`app/static/sw.js:10`：`const CACHE_NAME = 'calc-v94';` → `const CACHE_NAME = 'calc-v95';`

- [ ] **Step 5: 語法檢查 + 唯讀不變式確認**

Run: `node --check app/static/js/admin_audit.js && echo SYNTAX_OK`
Expected: `SYNTAX_OK`

Run: `grep -n "readOnly" app/static/js/admin_audit.js`
Expected: 命中 `rowHtml(e, tree, readOnly = false)`、`renderPending(body, sid, { readOnly = false } = {})`、兩處 `renderPending(tbody, storeId, { readOnly: true })`、以及 rowHtml/renderPending 內的 readOnly 分支。

Run: `grep -n "au-ro-tab-pending\|au-ro-tab-summary\|au-ro-tabbody" app/static/js/admin_audit.js`
Expected: 命中新兩 tab 結構。

- [ ] **Step 6: 全前端測試**

Run: `node --test tests/js/*.mjs`
Expected: 86 綠（本任務未加測試，確認未破壞既有）

- [ ] **Step 7: 手動驗證（啟本機 server）**

啟：`FLASK_APP=wsgi.py SECRET_KEY=dev E2E_LOGIN_BYPASS=true .venv/bin/python -m flask run --port 5001`
以 super_admin（經理）進稽核 → 選一家店 → 應見「待稽核 / 總表查詢」兩 tab；待稽核列的分類/金額/備註為純文字、無「打勾」鈕、頁尾無交班/結班；總表查詢可切換。主管身分進稽核 → 仍可編輯、打勾、交班/結班（外觀行為不變）。（真機/PWA 快取行為由使用者最終確認。）

- [ ] **Step 8: Commit**

```bash
git add app/static/js/admin_audit.js app/static/sw.js
git commit -m "feat(audit): 經理稽核=主管兩tab版面但唯讀、無交接班（readOnly 參數化）+ bump SW calc-v95"
```

---

### Task 2: 月報表單店在經理手機免橫拉（CSS）

**Files:**
- Modify: `app/static/css/app.css`（`.mb-admin-embed` 段落，`.wk-xt` embed 覆寫附近）
- Modify: `app/static/sw.js:10`（`CACHE_NAME` `calc-v95`→`calc-v96`）

**Interfaces:**
- Produces: 單店月報表（`.wk-xt.wk-xt-one`）在手機殼（`.mb-admin-embed`）內 `min-width:0`，填滿寬度免橫拉。
- 註：CSS 呈現改動，無自動測試；靠手動 QA + review。

- [ ] **Step 1: 加單店 embed 覆寫**

在 `app/static/css/app.css` 找到既有 embed 內 `.wk-xt` 覆寫段（現況約 1148–1150 行）：

```css
.mb-admin-embed .wk-xt{ table-layout:fixed; }
.mb-admin-embed .wk-xt th:first-child,
.mb-admin-embed .wk-xt td:first-child{ width:92px; min-width:92px; white-space:normal; word-break:break-word; }
```

在其後新增一條：

```css
/* 單店月報表只有「科目｜金額」兩欄——手機殼內免橫拉直接看到金額（多店/全部門市仍橫捲各店欄）。 */
.mb-admin-embed .wk-xt.wk-xt-one{ min-width:0; }
```

- [ ] **Step 2: bump SW 快取**

`app/static/sw.js:10`：`const CACHE_NAME = 'calc-v95';` → `const CACHE_NAME = 'calc-v96';`

- [ ] **Step 3: 確認 CSS + bump**

Run: `grep -n "wk-xt.wk-xt-one{ min-width:0" app/static/css/app.css`
Expected: 命中新規則。

Run: `grep -n "CACHE_NAME =" app/static/sw.js`
Expected: `calc-v96`。

- [ ] **Step 4: 全前端測試（確認未破壞）**

Run: `node --test tests/js/*.mjs`
Expected: 86 綠。

- [ ] **Step 5: Commit**

```bash
git add app/static/css/app.css app/static/sw.js
git commit -m "fix(report): 月報表單店在經理手機免橫拉直接見金額（.wk-xt-one embed min-width:0）+ bump SW calc-v96"
```

---

## Self-Review

**1. Spec coverage：**
- 特性 A（經理兩 tab 唯讀版面、無交接班）→ Task 1（rowHtml/renderPending readOnly + renderAuditReadonly 兩 tab）✅。
- 主管行為不變 → Task 1 readOnly 預設 false、主管分支逐字等價 ✅。
- 經理唯讀不變式 → readOnly 移除 select/input/打勾/actionBar、不 wireRows；Step 5 grep 佐證 ✅。
- 特性 B（月報表單店免橫拉，經理手機）→ Task 2 `.mb-admin-embed .wk-xt.wk-xt-one{ min-width:0 }` ✅。
- 後端不動 → 兩任務只碰前端 ✅。
- bump SW → Task 1 v94→v95、Task 2 v95→v96 ✅。

**2. Placeholder scan：** 無 TBD/TODO；每個 code step 皆含完整改前/改後碼與精確 grep。✅

**3. Type consistency：** `rowHtml(e, tree, readOnly=false)`、`renderPending(body, sid, {readOnly=false}={})`、呼叫端 `renderPending(tbody, storeId, {readOnly:true})`、`renderSummary(tbody, storeId)`——簽章一致；tab id `au-ro-tab-pending`/`au-ro-tab-summary`/`au-ro-tabbody` 前後一致；`CACHE_NAME` v94→v95→v96 連號一致；CSS class `.wk-xt-one` 與 JS `tableHtml` 輸出的 class 一致。✅
