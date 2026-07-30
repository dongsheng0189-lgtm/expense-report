# 裝置核准彈窗 + 角色選會計/經理免綁店別 設計

日期：2026-07-30
狀態：已與使用者確認，待實作

## 背景與需求

三塊調整（釐清後，主管權限維持現狀不動）：

### A. 裝置核准改成彈出視窗
裝置頁按「核准」目前把核准表單填進頁面**底部**的 `#dev-approve-panel`（inline），使用者要改成**彈出 modal**比較直覺。

### C. 角色選「會計/經理」自動免綁店別
建帳號/改角色時，若角色是 accountant（會計）或 super_admin（經理），**自動不用綁店別**（他們是跨店角色，store_id 應為 null）。目前經理建帳號一律被迫選店。

### 不動（已符合現狀）
- 主管（manager）維持現狀：只能建**當店員工**、不能改員工為主管——現行 `create_user`（`role=="employee" and store_id==actor.store_id`）、`set_user_role`（`@role_required("super_admin")`，主管不能改角色）、`_manages`（主管僅管本店員工）本來就這樣，**不改**。
- 經理建帳號 4 種角色可選——本來就有。

## 設計

### A. 裝置核准 modal（`app/static/js/admin_devices.js`）
- `showApprove(did, users)`：不再把表單塞進 `#dev-approve-panel`，改成建立一個 `.wk-modal-backdrop`+`.wk-modal` 浮層 append 到 body（沿用 `wk_modal.js` 同款樣式類別），表單內容（綁現有／建新帳號／裸核准 + 確認/取消）搬進 modal body。
- 關閉：取消鈕／點背景／Esc → 移除 modal。核准成功 → 移除 modal + `loadList()`。
- `confirmApprove` 改吃 modal 元素（原本吃 panel），邏輯不變。
- `#dev-approve-panel` 容器可移除（不再使用）。

### C. 角色→店別綁定規則
**規則（權威）**：`role ∈ {accountant, super_admin}` → `store_id = null`；`role ∈ {employee, manager}` → 需有 store_id。

**前端 — 經理建帳號表單（`admin_accounts.js` renderCreateForm）**：
- 角色下拉 `#acc-role` 加 change 監聽：選 accountant/super_admin → 隱藏店別下拉 `#acc-store`；選 employee/manager → 顯示。
- `createUser()`：role ∈ {accountant, super_admin} 時不驗店、不帶 store_id（或帶 null）；employee/manager 時維持必填店。

**前端 — 經理改角色/店（`admin_accounts.js` 列表）**：
- `roleCell` change → `setUserRole` 成功後 `loadList()`（現行已如此）；後端把該人 store 清 null → 重繪後 `storeCell` 顯示「無」。
- `storeCell`：使用者 role ∈ {accountant, super_admin} → 顯示「無」靜態文字（不給店別下拉，因為不綁店）；employee/manager → 維持店別下拉。

**前端 — 裝置核准的建新帳號（`admin_devices.js` showApprove）**：
- 角色下拉 `#ap-nu-role` 加 change：選 accountant/super_admin → 隱藏 `#ap-nu-store`；否則顯示。
- `confirmApprove` 的 `new` 分支：role ∈ {accountant, super_admin} 時 `nu.store_id` 不帶（null）。

**後端把關（`app/admin/routes.py`）**：
- `create_user`：`role ∈ {accountant, super_admin}` → 強制 `store_id = None`（忽略傳入值）；`role ∈ {employee, manager}` → `store_id` 必須存在且有效（None 則 400）。主管既有限制（role==employee、store==actor.store_id）不變且優先。
- `set_user_role`（super_admin only，現有）：新 role ∈ {accountant, super_admin} → 同時 `target.store_id = None`。既有「不可改自己/不可降級最後一位經理」守門不變。

## 元件邊界
- `admin_devices.js`：核准 modal（建/移除浮層）+ 角色→店別 toggle；`approveDevice` 契約不變。
- `admin_accounts.js`：建帳號表單 role→store toggle、`storeCell`/`createUser` 依角色決定店別；`setUserRole`/`setUserStore`/`createUser` API 契約不變。
- `admin/routes.py`：`create_user`/`set_user_role` 內加角色↔店別不變式；回傳格式不變。

## 錯誤處理
- 建帳號選 employee/manager 未選店 → 前端「請選擇店別」；後端 400 防禦。
- modal 取消/背景/Esc → 純關閉，不送任何請求。

## 測試策略
- **後端（有測試）**：pytest 覆蓋 `create_user`（accountant/super_admin 建立後 store_id 為 null、employee/manager 缺 store→400）、`set_user_role`（改成 accountant/super_admin 後 store_id 被清 null）。TDD。
- **前端（DOM 呈現）**：modal 顯示/關閉、role→store toggle 屬 DOM 副作用，依既有慣例不新增 node 測試，靠手動 QA + review；既有 node 86 不破。

## 共同
- 改前端 → bump `app/static/sw.js` CACHE_NAME（實作時確認現值遞增）。

## 手動 QA
- 裝置頁按核准 → 彈出視窗（非底部）；取消/背景/Esc 關閉；核准成功關閉並刷新。
- 經理建帳號：選會計/經理 → 店別欄消失、可直接建立（該帳號 store 為無）；選員工/主管 → 需選店。
- 經理把某員工改成會計/經理 → 店別自動變「無」；改回員工 → 可再指定店。
- 主管建帳號：仍只有員工、綁本店（不變）。
