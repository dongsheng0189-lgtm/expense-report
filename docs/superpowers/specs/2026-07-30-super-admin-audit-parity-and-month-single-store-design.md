# 經理稽核＝主管兩tab版面(唯讀) + 月報表單店免橫拉 設計

日期：2026-07-30
狀態：已與使用者確認，待實作

## 背景與問題

兩個獨立前端調整（承接同日稍早「經理稽核可查不同天」之後的再調整）。

### 特性 A — 經理稽核版面跟主管一樣，但仍唯讀、無交接班
同日稍早已把經理（super_admin）選店後的檢視改為委派主管的 `renderSummary`（單一「總表查詢」唯讀視圖）。使用者進一步要求：經理稽核 UI **跟主管一樣**（主管有「待稽核 / 總表查詢」兩個 tab），差別只在**沒有交班/結班**；並確認經理**仍唯讀**（不能改金額/分類、不能打勾）。

即：經理稽核 = 主管的兩 tab 版面，但整體唯讀、無任何寫入操作（無編輯輸入、無打勾、無交班/結班）。

### 特性 B — 月報表看單間店在經理手機需橫拉才看得到數字
經理手機後台（`.mb-admin-embed`）月報表，選單間店時仍要水平捲動才看得到「金額」欄。根因：CSS `.wk-xt.wk-xt-one`（單店變體）仍設 `min-width:420px`，超過手機視窗寬（~360px）→ `.table-wrap` overflow-x 橫捲。單店表只有「科目｜金額」兩欄，不需 420px 下限。

## 設計

### 特性 A：經理兩 tab 唯讀版面（`app/static/js/admin_audit.js`）

以 `readOnly` 參數把主管既有的 `renderPending`/`rowHtml` 參數化；主管行為（`readOnly=false` 預設）完全不變。

**`renderAuditReadonly` 選定店分支**（現況：back-bar + 委派單一 `renderSummary`）改為 back-bar + 主管式兩 tab：
- tab bar 沿用主管的 `.audit-sub` / `.ap-tab` class（版面一致）：「待稽核」`#au-ro-tab-pending`、「總表查詢」`#au-ro-tab-summary`。
- 內容容器 `#au-ro-tabbody`。
- 「待稽核」→ `renderPending(tbody, storeId, { readOnly: true })`；「總表查詢」→ `renderSummary(tbody, storeId)`（本就唯讀）。
- 預設 active =「待稽核」（與主管一致）。
- 保留 toolbar（交接班稽核/唯讀/「經理僅檢視結果」）與「返回全部門市」back-bar、`storeId==null` 選店空狀態。

**`renderPending(body, sid, { readOnly = false } = {})`**：
- `readOnly` 時：不抓分類清單（`tree` 用 `[]`）、不呼叫 `wireRows`（不掛編輯/打勾 handler）、**不 append `actionBar`**（無交班/結班、無即時小計）；仍呼叫 `wireTrails`（歷程唯讀可看）。
- 逾期橫幅 `overdueBannerHtml` 保留（唯讀資訊，經理檢視店況）。
- rows 走 `rowHtml(e, tree, readOnly)`。

**`rowHtml(e, tree, readOnly = false)`**：
- `readOnly` 時，把三個可編輯儲存格換成純文字，並移除「打勾」鍵：
  - 分類：`<select>` → `escapeHtml(e.category_name || '未分類')`（payload 已含 `category_name`，見 `serialize_audit_item`）。
  - 金額：`<input>` → `escapeHtml(String(e.amount ?? ''))`。
  - 備註：`<input>` → `escapeHtml(e.note || '')`。
  - 末欄：移除 `data-act="check"` 的「打勾」鈕；保留退回原因（`e.is_rejected`）與「歷程」鈕（`has_audit_log`）。
  - `data-id`/`data-f` 這些編輯鉤子在 readOnly 列可省（無 wireRows），保留亦無害；以簡潔為準移除 `data-f`，`data-trail` 保留給 wireTrails。
- 主管（`readOnly=false`）分支與現行**逐字不變**。

**唯讀不變式**：經理路徑不呼叫任何 `auditEdit`/`auditCheck`/`auditHandover`；無 `<select>`/`<input>`/打勾/交班/結班 進入 DOM。

**授權**：`/audit/pending`、`/audit/summary-dates`、`/audit/by-date`、`/expenses/<id>/logs` 皆 `@role_required("manager","super_admin")`（pending/summary/by-date 經 `_scope_store_id` 帶 store_id；logs 明確允許 super_admin）。**後端不動**。

### 特性 B：月報表單店在經理手機免橫拉（`app/static/css/app.css`）

新增一條 embed 內單店覆寫：

```css
.mb-admin-embed .wk-xt.wk-xt-one{ min-width:0; }
```

- 讓單店表格（`table-layout:fixed` + 首欄 92px + `width:100%`）填滿手機殼寬度，「金額」欄直接可見、不再被 420px 下限逼出橫捲。
- 桌面（非 embed）與多店（全部門市，`.wk-xt` 非 `.wk-xt-one`）不受影響。

## 共同
- 改前端 static → bump `app/static/sw.js` CACHE_NAME：特性 A `calc-v94`→`calc-v95`，特性 B `calc-v95`→`calc-v96`（各 frontend commit 自帶 bump）。

## 元件邊界
- `renderAuditReadonly`：經理唯讀稽核殼（選店空狀態 / toolbar / back-bar / 兩 tab 切換）；委派 `renderPending(readOnly)` 與 `renderSummary`。介面 `renderAudit(...)` 不變。
- `renderPending(body, sid, {readOnly})`：主管與經理共用；`readOnly` 決定編輯/打勾/action bar/分類抓取。
- `rowHtml(e, tree, readOnly)`：主管與經理共用；`readOnly` 決定可編輯儲存格與打勾鍵。
- CSS：新增一條 scope 在 `.mb-admin-embed` 的單店覆寫，邊界清楚。

## 錯誤處理
- 經理選店後該店無待稽核 → 「沒有待稽核單據」；無營業日 → 總表 tab 空表，皆不報錯。
- 歷程載入失敗 → `wireTrails` 既有 try/catch。

## 測試策略
- DOM 呈現改動、無可抽離純邏輯，依既有慣例（`admin_audit.js` 無 node 測試）**不新增自動測試**，靠手動 QA + review；既有 `node --test tests/js/*.mjs`（86）不破。後端未動，pytest 不受影響。

## 交付 / 合併
與後續其他改動一併，最終整分支 review 後**問使用者才 push**。

## 手動 QA（真機/桌面）
- 經理登入 → 稽核 → 選店 → 出現「待稽核 / 總表查詢」兩 tab；待稽核為唯讀（分類/金額/備註為文字、無打勾、無交班/結班），可看歷程；總表查詢可查不同天。
- 經理畫面**無任何**編輯/打勾/交班/結班入口。
- 主管稽核行為與外觀**完全不變**（仍可編輯、打勾、交班/結班二次確認）。
- 經理手機月報表選單間店 → 直接看到金額，不需橫拉；全部門市（多店）仍可橫捲各店欄。
