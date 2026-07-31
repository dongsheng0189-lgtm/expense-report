# 會計端核銷 4 項調整設計

日期：2026-07-31
狀態：設計已與使用者確認，待寫 plan

## 問題（使用者真機測試發現）

1. **會計自建單被退回會跑到主管那邊**：會計自建單（`/reconcile/manual`）目前也能被「退回」，退回後 `status=rejected` → 進主管待稽核清單。但自建單從沒經主管、應只有會計自己處理，不該有退回。
2. **主管核准的單，會計不該能改金額**：會計只做稽核/分類確認，金額有問題應「退回給主管確認」，不是自己改。目前 `edit` 讓會計連金額都能改。
3. **「神秘彩金」「公關費」不該給主管/員工看到**：這兩個分類只有會計會用（自建單可能要用），主管稽核與員工拍單的分類選單不該出現。
4. **一鍵核銷把所有單都灌進分類學習**：目前每次核銷都捕捉 keyword→分類。應改成「**會計有調整分類**」時才收錄，否則批次核銷會把一堆沒調整過的也灌進去。

## 判別關鍵（重要）

- **會計自建單（manual）** = `Expense.audited_at IS NULL`（從沒被主管 `/audit/<id>/check` 打勾）。
- **主管核准的單** = `Expense.audited_at IS NOT NULL`。
- ⚠️ **不可用 `is_no_receipt` 判別**：員工「無單據補登」(`/expenses/no-receipt`) 也是 `is_no_receipt=True`，但它有走主管打勾（`audited_at` 有值），屬「主管核准單」。唯一可靠判別是 `audited_at`。

## 設計

### ① 自建單不能退回（`app/reconcile/routes.py` `reject`）

- `reject(eid)`：在既有狀態檢查後加一道——若 `e.audited_at is None`（自建單）→ 回 409 `not_rejectable`（沿用既有錯誤碼），不改狀態。
- 主管核准單（audited_at 有值）仍可退回（不變）。
- **前端**（`reconcile.js`）：自建單那列**不渲染「退回」鈕**（靠新增的 `manager_audited` 旗標判斷，見「payload」）。

### ② 主管核准單：會計只能改分類、不能改金額（`app/reconcile/routes.py` `edit`）

- `edit(eid)`：若 `e.audited_at is not None`（主管核准單）且請求帶了 `amount` → 回 409 `amount_not_editable`（新錯誤碼），不套用。只允許改 `category_id`。
- 若 `e.audited_at is None`（自建單）→ 金額 + 分類都可改（會計自己的單）。
- **前端**：主管核准單的**金額欄唯讀**（disabled）、只有分類下拉可改；自建單金額可改。

| 單子 | 退回 | 改金額 | 改分類 |
|---|---|---|---|
| 主管核准（audited_at 有值） | ✅ 退回給主管 | ❌ | ✅ |
| 會計自建（audited_at 空） | ❌ | ✅ | ✅ |

### ③ 「神秘彩金」「公關費」改成會計專用（`app/expenses/routes.py` `categories`）

- 新增常數 `ACCOUNTANT_ONLY_CATEGORIES = {"神秘彩金", "公關費"}`（放 `app/seeds/categories_data.py` 或 `app/config.py`，單一來源）。
- `GET /expenses/categories`：若 `current_user().role != "accountant"`，**濾掉**名稱在該集合的 level-2 項目（level-1 父科目「其他費用」仍在、只是少這兩個子項）。會計角色照樣看得到全部。
- **分類仍留在種子與資料庫**（不刪、不改結構、不動 migration）；只是非會計角色的選單看不到。
- 涵蓋範圍確認：員工（`pending.js`）、主管稽核（`manager_audit_mobile.js`/`admin_audit.js`）、會計（`reconcile.js`）**都走同一個 `/expenses/categories`**，故單點過濾即全涵蓋。

### ④ 分類學習只在「會計編輯分類」時收錄

- **移除** `_approve_one`（`app/reconcile/routes.py`）內的 `record_reconciled(e)` 呼叫 → 核銷（單筆 `approve` + 一鍵 `approve-batch`）**不再**捕捉學習。
- **改在** `edit(eid)`：當請求帶 `category_id` 且**新值與舊值不同**（會計真的改了分類）→ 在設好 `e.category_id = 新值` 後呼叫 `record_reconciled(e)`（用新分類 + 該單 OCR 關鍵詞收錄），比照原本用 `try/except`＋`begin_nested` 包裹，學習失敗不影響編輯。
- 自建單無 OCR `items` → `record_reconciled` 本就跳過，故自建單改分類不會誤收（符合預期）。

### payload 調整（`app/reconcile/serialize.py`）

- `serialize_reconcile_item` 目前**沒有**曝露 `audited_at`。新增一個衍生布林 **`manager_audited`**（= `e.audited_at is not None`）給前端，用來決定：退回鈕是否顯示（①）、金額欄是否唯讀（②）。不直接曝 `audited_at` 時間戳（前端只需要布林）。

## 測試

- ① `reject`：自建單（audited_at 空）→ 409 `not_rejectable`、狀態不變；主管核准單仍可退回。
- ② `edit`：主管核准單帶 `amount` → 409 `amount_not_editable`、金額不變；只帶 `category_id` → 成功。自建單帶 `amount` → 成功改。
- ③ `categories`：以 employee/manager 身分呼叫 → 回傳**不含**「神秘彩金」「公關費」；以 accountant 身分 → 含。
- ④ 學習：`approve`/`approve-batch` 後學習表**無**新增；`edit` 把分類改成不同值後學習表有 keyword→新分類；改成相同值或只改金額 → 無新增；自建單（無 items）改分類 → 無新增。
- `serialize_reconcile_item` 回傳含 `manager_audited` 布林且值正確。

## 影響檔案

- `app/reconcile/routes.py`：`reject`（擋自建單）、`edit`（擋主管核准單改金額 + 改分類時收學習）、`_approve_one`（移除學習捕捉）。
- `app/reconcile/serialize.py`：加 `manager_audited`。
- `app/expenses/routes.py`：`categories` 依角色濾會計專用分類。
- `app/seeds/categories_data.py`（或 config）：`ACCOUNTANT_ONLY_CATEGORIES` 常數。
- `app/static/js/reconcile.js`：自建單隱藏退回鈕、主管核准單金額欄唯讀。
- `app/static/sw.js`：bump CACHE_NAME（動前端）。
- 對應測試。

## 非目標／保留不動

- 不刪分類、不改 Category 結構、不動 migration（③ 純角色過濾）。
- 主管稽核端改金額/分類的權限不變（本次只收斂會計端）。
- 分類學習的釘選/刪除/覆蓋邏輯不變（只改「何時收錄」）。
- 既有「已被誤退回的自建單」（若有）屬一次性資料狀況，本次修法防止再發生；如需清理可另行以資料調整處理，不納入本 plan。
