# 經理稽核畫面：可查不同天的已交班資料（等同主管總表查詢、無交接班）設計

日期：2026-07-30
狀態：已與使用者確認方向（「繼續工作」授權以判斷值進行），待實作

## 背景與問題

經理（super_admin）的稽核畫面目前（`app/static/js/admin_audit.js` 的 `renderAuditReadonly`）：
- 已是唯讀、無交接班/打勾（toolbar「經理僅檢視結果」）。
- 選定店後透過 `auditSummaryDates(storeId)` 取營業日清單，但**寫死只看 `dates[0]`（最新一天）**，用簡化的 `readonlyRowHtml`（單據/店別/分類/金額/稽核狀態 5 欄）呈現。
- **沒有日期選擇器 → 無法查其他天的雜特支狀況。**

主管（manager）的「總表查詢」tab（同檔 `renderSummary`）則已具備：
- `<input type="date">` 日期選擇器（`max=今日`，change 重載）。
- 依營業日 + 班別分組的唯讀明細表（單號/建立/建立者/圖/摘要/分類/金額/備註/燈/狀態/稽核者/歷程）。
- 完全唯讀（無編輯、無交班/結班——那些在「待稽核」tab）。

使用者需求：讓經理能**看到已交班的資料**、且能**查詢不同天**的雜特支狀況，**等同主管（總表查詢）權限、但沒有交接班選項**。

## 設計

經理選定店後的檢視，改為**重用主管的 `renderSummary`**（日期選擇器 + 班別分組唯讀明細 + 歷程），取代現行寫死最新一天的 `readonlyRowHtml` 表格。

理由：
- 這正是「等同主管總表查詢」——同一份資料流（`auditSummaryDates`/`auditByDate`）、同樣的日期選擇器、同樣的班別分組唯讀明細，且 `renderSummary` 本就完全唯讀、無交接班。
- DRY：不另寫一份日期選擇器邏輯；共用同一個 `renderSummary`。
- 經理不會拿到主管的「待稽核」可編輯 tab（那才有交班/結班/打勾），維持唯讀檢視定位。

### 授權（後端，已確認無需改動）
`renderSummary` 用到的三個端點對 super_admin 皆已授權：
- `GET /audit/summary-dates`、`GET /audit/by-date`：`@role_required("manager","super_admin")`，super_admin 經 `_scope_store_id()` 帶 `store_id`（經理現況本就這樣呼叫）。
- `GET /expenses/<id>/logs`（歷程）：明確允許 `user.role == "super_admin"`。
本特性為**純前端**改動。

### 前端改動（`app/static/js/admin_audit.js`）
- `renderAuditReadonly`：保留 toolbar（交接班稽核/唯讀/經理僅檢視）、`storeId == null` 的「全部門市」空狀態 + 選店快速鍵、`返回全部門市` back-bar。
- 選定店（`storeId != null`）分支：不再自行 `auditSummaryDates`+`auditByDate(dates[0])`+組表；改為在 back-bar 下方放一個容器並呼叫 `renderSummary(容器, storeId)`（同檔既有函式，直接呼叫）。
- `renderSummary` 為同檔內部函式（非 export，`renderAuditReadonly` 可直接呼叫）、簽章 `renderSummary(body, sid, dateStr)`；經理傳 `sid = storeId`。
- 移除因此不再被任何地方使用的 `readonlyRowHtml`（死碼；實作時先 `grep` 確認無其他引用再刪）。

### 呈現
- 經理與主管的「總表查詢」看到相同明細欄位（含建立者/稽核者/歷程/燈號），僅外層包著經理的 toolbar + 選店/返回框。
- 日期選擇器 `max` 為該店最新營業日；無資料時顯示「當天沒有單據」。

## 元件邊界
- `renderAuditReadonly`：經理唯讀稽核殼（全部門市空狀態 / 選店 / toolbar / back-bar）；選定店後**委派** `renderSummary` 呈現內容。介面 `renderAudit(container, identity, storeId, stores)` 不變。
- `renderSummary(body, sid, dateStr)`：不動其實作；經理與主管共用，`sid` 為 undefined（主管本店）或 storeId（經理指定店）。
- 死碼 `readonlyRowHtml` 移除。

## 錯誤處理
- 選店後該店無營業日 → `renderSummary` 內 `dates=[]` → 空表「當天沒有單據」，不報錯。
- 歷程載入失敗 → `wireTrails` 既有 try/catch 顯示「歷程載入失敗」，不擋主流程。

## 測試策略
- 此為 DOM 呈現改動、無可抽離純邏輯，依既有慣例（`admin_audit.js` 無 node 測試）**不新增自動測試**，靠手動 QA + review 把關。既有 `node --test tests/js/*.mjs`（86 綠）須不被破壞。
- 後端未動，pytest 不受影響。

## 共同
- 動到 `app/static/*` → bump `app/static/sw.js` CACHE_NAME（現值待實作時確認，本特性 `calc-v93`→`calc-v94`）。

## 交付 / 合併
與近期其他待 push 的改動（總表結班化、交班確認+session 踢出）一併**等使用者同意才 push**。最終一次 opus 整分支 review 涵蓋全部。

## 手動 QA（真機/桌面）
- 經理登入 → 稽核 → 選一家店 → 出現日期選擇器；改日期能看到該天各班別的已交班明細（含歷程按鈕可展開）。
- 經理畫面**無**交班/結班/打勾/取消任何可寫操作。
- 返回全部門市 → 換另一家店 → 日期查詢各自獨立正確。
