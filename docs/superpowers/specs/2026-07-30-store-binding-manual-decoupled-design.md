# 店別綁定改「手動選擇（含不選店）、與角色脫鉤」設計

日期：2026-07-30
狀態：已與使用者確認，待實作

## 背景與需求

今天稍早（批4）做的「角色選會計/經理自動免綁店」把店別綁定與角色耦合（會計/經理強制 null、員工/主管強制有店）。使用者要改成更簡單直覺的**手動模型**，並拿掉裸核准：

- 店別一律是**手動選擇**：下拉多一個「**不選店**」選項，**預設就是不選店**，由建立者自己決定。
- **經理（super_admin 操作者）**：可自由選「不選店」或任一間店（預設不選店）。
- **主管（manager 操作者）**：店別欄**只顯示自己那間店的代碼、鎖定不可改**（送出固定本店）。
- **店別與角色完全脫鉤**：員工/會計/經理都可以「不綁店」，任何角色也都可綁店（由建立者決定）。**拿掉批4的「員工/主管一定要有店」「會計/經理一定沒店」強制規則。**
- **裝置核准拿掉「裸核准」**（只剩：綁現有使用者 / 建新帳號並綁定）。選「不選店」→ 裝置也不綁店（沿用批4「裝置＝認證用、store 可 null」）。

## 設計

### 前端 — 帳號建立表單（`admin_accounts.js` renderCreateForm）
- **角色下拉不變**（super_admin 四角色 / 主管固定員工）。**移除批4的角色→店別 toggle**（syncStore）。
- **店別欄一律顯示**為下拉：
  - super_admin：`<option value="" selected>不選店</option>` + 各店（顯示**店碼** `s.code`）。
  - manager：只顯示自己那間店的店碼、`disabled`（值＝identity.store_id）。
- `createUser`：
  - super_admin：`store_id = 選中值 ? int : null`（不選店＝null）。移除批4會計/經理略過店的邏輯與「請選擇店別」擋。
  - manager：`role='employee'`、`store_id = identity.store_id`（不變）。

### 前端 — 帳號列表店別欄（`admin_accounts.js` storeCell）
- **移除批4「會計/經理回無」早退**。
- super_admin：下拉「不選店」+ 各店（店碼），可自由改（沿用 data-storesel change → setUserStore）。
- manager：**只讀顯示本店店碼**（不給下拉，鎖定不可改）。

### 前端 — 裝置核准 modal（`admin_devices.js` showApprove / confirmApprove / loadUsers）
- **移除「裸核准」radio 及其 store 下拉與 confirmApprove bare 分支**（只剩 bind / new）。
- 「建新帳號」的店別欄同帳號表單：super_admin＝不選店+各店（店碼）；manager＝本店店碼 disabled。
- **移除批4的角色→店別 toggle**（店別一律顯示）。
- `confirmApprove` new 分支：super_admin `store_id = 選中值 ? int : null`（移除批4會計/經理略過邏輯）；manager 不帶（後端用 actor.store_id）。
- 預設 mode 仍 bind（既有 checked）。

**「綁到現有使用者」清單依店別過濾**：
- **主管**：只列「已建立在自己店別」的帳號——`loadUsers` 對 manager 走 `getUsers(undefined)`（後端已 scope 本店），行為不變。
- **經理**：modal 內多一個**店別過濾下拉** `#ap-bind-store`（「全部店」預設 + 各店店碼）。「全部店」→ 列全部帳號；選某店 → 只列該店帳號。做法：`loadUsers` 對 super_admin 改走 `getUsers(null)`（載入**全部**使用者，跨 header 選店），modal 內 `#ap-bind-store` change 時 client-side 依 `user.store_id` 過濾重繪 `#ap-bind` 選項（store_id=null 的跨店帳號僅在「全部店」出現）。裝置清單 `userName` 解析沿用同一份 users（全部）無影響。

### 後端（`app/admin/routes.py`）— 反轉批4耦合
- `create_user`：**移除角色↔店別不變式**（拿掉「會計/經理→store=None」「員工/主管缺店→400」）。store_id 依傳入正規化+驗證存在（None 允許）。**保留** manager 分支（role!=employee 或 store!=本店 → 403）。
- `set_user_role`：**移除改角色時清 store**（店與角色各自獨立）。守門（不可改自己/不可降級最後一位經理）不變。
- `approve_device`：**移除「裸核准」分支**（無 new_user 且無 bound_user_id → 400 `nothing to approve`）。new_user 的 super_admin 店別自由（不選店/None 允許，有值則驗證）；manager 仍鎖本店。**移除 store_required guard**（店別可為 None）。bind 分支不變（resolved = target.store_id，可為 None）。

### 特性 D — 裝置核准「建新帳號」也要錄臉（補齊鐵律缺口）
現況：帳號頁建帳號有錄臉（`#acc-cap`/pendingFace/face_image），`create_user` 要求並存臉；但**裝置核准的「建新帳號」（`admin_devices.js` modal + 後端 `approve_device` new_user 路徑）沒有錄臉、也沒存臉** → 這條建出來的帳號無臉，違反「建帳號必錄臉」鐵律。要補齊：
- **前端 modal（`admin_devices.js`）**：「建新帳號」子表單加**錄臉**按鈕 + 隱藏 `<video>`/`<canvas>`，沿用帳號頁的 `Camera` 兩段式（第一次開相機、第二次拍攝存 pendingFace、擷取後關相機、影像不落地）。modal 關閉時 `cam.stop()`。confirmApprove 的 `new` 模式：無 pendingFace 則擋（「請先錄臉才能建立帳號」），有則帶 `new_user.face_image`。
- **後端（`approve_device` new_user 路徑）**：比照 `create_user`——`face_image` 有值→`encode_face_async`（None→400 `face_not_found`）；無值且 `REQUIRE_FACE_ON_CREATE`→400 `face_required`；成功則存 `u.face_encoding`。
- **綁現有使用者/裸核准（已移除）**不需錄臉（只有建新帳號才錄）。

## 元件邊界
- `admin_accounts.js`：建帳號表單店別下拉（不選店預設、super 自由/manager 鎖本店 disabled）、createUser 送 store 或 null、storeCell（super 下拉可改 / manager 只讀）。
- `admin_devices.js`：核准 modal 去裸核准、建新帳號店別同帳號表單、confirmApprove 送 store 或 null。
- `admin/routes.py`：create_user/set_user_role/approve_device 去除角色↔店別耦合；store 全程可為 null。

## 錯誤處理
- 不選店 → store_id=null，全程允許。
- 裝置核准無帳號資訊（既無 new_user 也無 bound_user_id）→ 400 `nothing to approve`。
- manager 送非本店/非員工 → 既有 403（不變）。

## 測試策略
- **後端（有測試）**：改寫 `tests/test_admin_role_store_binding.py` 反映新語意：
  - create：super_admin 建員工不帶店 → 200 且 store 為 null；建會計帶店 → 200 且 store 保留（不再強制 null）。
  - set_user_role：改成會計不清 store（store 保留）。
  - approve_device：super_admin 建帳號不選店 → 200、user+device store 皆 null；無 new_user 無 bound_user_id → 400 nothing to approve。
  - **保留** `test_manager_create_non_employee_stays_403`（主管限制不變）。
- **前端（DOM）**：不新增 node 測試（比照慣例），手動 QA + review；node 86 不破。

## 共同
- 改前端 → bump `app/static/sw.js` CACHE_NAME（現值 `calc-v100`，實作時遞增）。

## 手動 QA
- 經理建帳號：店別預設「不選店」，可選任一店或不選；任何角色都能不綁店或綁店。
- 主管建帳號：店別欄顯示本店店碼、鎖定不可改；只能建員工。
- 帳號列表：經理可改任何人店別（含改成不選店）；主管的店別欄只讀本店。
- 裝置核准：無裸核准；建新帳號店別同上；不選店→裝置也不綁店。
- 裝置核准綁現有使用者：主管只看得到本店帳號；經理有「全部店/選店」過濾，選店只列該店帳號。
