# 經理手機稽核改用主管手機卡片版（唯讀、無交接班、免橫拉）設計

日期：2026-07-30
狀態：已與使用者確認，待實作

## 背景與問題

同日稍早把經理（super_admin）手機稽核做成「兩 tab」，但**用錯了底層**：經理手機殼 `super_app.js` 把**桌面寬表格** `admin_audit.js` 的 `renderAudit` 塞進 `.mb-admin-embed`，導致在手機上**又寬又要水平橫拉**，且**與主管手機版長得不一樣**。

主管手機稽核用的是**卡片版** `manager_audit_mobile.js`（`renderAuditPane`：待稽核可編輯卡 + 總表查詢唯讀卡，`.mb-au-card`/`.mb-ro-card`，垂直卡片、**不橫拉**）。

使用者要求：經理手機稽核要**跟主管手機一模一樣**（待稽核 + 總表查詢），只差**沒有交班/結班**且**唯讀**；且不要再需要橫拉。

## 設計

經理手機稽核改用主管手機的 `renderAuditPane`（卡片版），並把它**參數化**成可唯讀、可鎖指定店：

### 1. 參數化 `app/static/js/manager_audit_mobile.js`
- `renderAuditPane(container, { onSubtotalChange, sid = undefined, readOnly = false } = {})`。
- 移除模組級 `const SID = undefined`，改由參數 `sid` 傳遞（主管不傳＝`undefined`＝後端用本店；經理傳 `storeId`）。以下全部改吃 `sid`：`renderPending`、`renderSummary`、`overdueHtml`、`refreshSubtotal`、`wireCards` 內的 `auditEdit`/`auditCheck`（僅可編輯路徑用）。
- `readOnly` 貫穿 `renderPending`→`cardHtml`/`wireCards`：
  - **`cardHtml(e, tree, readOnly)`**：`readOnly` 時分類/金額/備註改成純文字（保留 `.mb-au-field` 版面：`<span>` 顯示 `escapeHtml(e.category_name||'未分類')`、`escapeHtml(String(e.amount??''))`、`escapeHtml(e.note||'')`），**移除「✓ 打勾」鈕與 err**；保留燈號、退回旗標、歷程 toggle、縮圖。
  - **`wireCards(body, onSubtotalChange, sid, readOnly)`**：兩路徑都掛縮圖 lightbox 與歷程 toggle（歷程唯讀可看，`/expenses/<id>/logs` 允許 super_admin）；`readOnly` 時**不掛**分類/備註 change 與打勾（那些元素在唯讀卡不存在）。
  - `readOnly` 時 `renderPending` 不需 `onSubtotalChange`（經理無 action bar），`tree` 仍抓（唯讀不需下拉，可傳 `[]` 省一次請求）。
- `renderSummary` 本就唯讀（`roCardHtml` 卡片 + 日期選擇器），只需改吃 `sid`。
- **主管路徑（`sid=undefined`、`readOnly=false` 預設）行為與外觀完全不變**。

### 2. 經理手機殼 `app/static/js/super_app.js` 改用卡片版
- import 由 `renderAudit`（admin_audit.js）改為 `renderAuditPane`（manager_audit_mobile.js）。
- audit pane：
  - `state.storeId == null`（全部門市）→ 顯示「請先在上方選擇門市，再檢視稽核」提示（稽核為單店；抬頭 `#ap-store` 負責選店，change 已重繪 pane）。
  - 選定店 → `renderAuditPane(el, { sid: state.storeId, readOnly: true })`（卡片版、唯讀、鎖該店）；**不掛 action bar**（無交班/結班）。
- 更新殼內過時註解（稽核不再「重用電腦版 render 包 .mb-admin-embed」）。

### 3. 不動的部分
- 主管手機（`manager_app.js`）：仍 `renderAuditPane(el, { onSubtotalChange })`（sid 預設 undefined、readOnly 預設 false）＋ `wireActionBar`（交班/結班）——**零改動**。
- 經理**桌面**（`admin.js`→`admin_audit.js` 的 `renderAuditReadonly` 兩 tab 唯讀表格）維持同日稍早成果——使用者遇到的是手機，桌面不受本次影響。
- 後端不動（pending/summary-dates/by-date/overdue/expenses logs 對 super_admin 已授權）。

## 元件邊界
- `renderAuditPane(container, { onSubtotalChange, sid, readOnly })`：主管與經理共用的手機卡片稽核；`sid` 決定看哪家店、`readOnly` 決定可否編輯/打勾。
- `cardHtml(e, tree, readOnly)` / `wireCards(body, onSubtotalChange, sid, readOnly)`：主管與經理共用。
- `super_app.js` audit pane：選店守門 + 委派 `renderAuditPane(readOnly)`。

## 錯誤處理
- 經理未選店 → 提示選店，不呼叫任何 API。
- 該店無待稽核/無營業日 → 「沒有待稽核單據」/「當天沒有單據」。
- 歷程載入失敗 → 既有 try/catch。

## 測試策略
- DOM 呈現改動、無可抽離純邏輯，依既有慣例（manager_audit_mobile.js/super_app.js 無 node 測試）**不新增自動測試**；靠手動 QA + review（可用 headless Chrome CDP 驗經理卡片唯讀、主管卡片仍可編輯）。既有 `node --test tests/js/*.mjs`（86）不破。後端不動。

## 共同
- 改前端 → bump `app/static/sw.js` CACHE_NAME `calc-v96`→`calc-v97`。

## 交付 / 合併
與後續一併，最終整分支 review 後**問使用者才 push**。

## 手動 QA（真機）
- 經理手機 → 稽核 → 選店 → 見卡片版「待稽核 / 總表查詢」，**免橫拉**；待稽核卡唯讀（分類/金額/備註文字、無打勾）、可展歷程；總表查詢可查不同天。無交班/結班。
- 未選店 → 提示先選門市。
- 主管手機稽核**完全不變**（卡片可編輯、打勾、交班/結班二次確認）。
