# Phase 2 P2-b②：資安告警 UI + 帳號軟刪除 設計文件

> 分支 `feat/phase2-security`（承接 P2-b① 登入鎖定，已產出 `SecurityEvent`/`LoginLock`）。
> 本文件涵蓋**兩個獨立功能**：A. super_admin 資安告警 pane（含解鎖/封鎖裝置）、B. 帳號軟刪除（開放主管+經理）。兩者共用 admin 基礎設施但可獨立實作。

## 背景與目標
P2-b① 已在登入連續失敗達門檻時寫入 `SecurityEvent(event_type="login_lockout")` 並在 `LoginLock` 記錄鎖定狀態，但**目前全 repo 無任何讀取路徑**。本階段：
- **功能 A**：讓經理（super_admin）在 app 內看到資安事件（紅點提醒）、對「目前鎖定中」的裝置**解鎖**或**封鎖（撤銷裝置）**——後者對應「公務機遺失被亂 try」的止血。
- **功能 B**：帳號可**刪除**（員工離職/異動）。因報帳/稽核/交接軌跡是本系統核心價值且外鍵多為 NOT NULL，硬刪不可行 → 採**軟刪除**：帳號列保留、標記刪除時間、名字保留並在歷史顯示標「（已離職）」、不能登入、從管理清單消失。開放**主管+經理**（主管受既有 `_manages` 限本店員工）。

## 全域約束（binding）
- **不輪詢；狀態全進 DB**（CLAUDE.md 鐵律）：紅點計數不用 `setInterval`；於 app 掛載打一次、切 pane 時再取。
- **時間**：DB 存 UTC；UI 一律台灣時間，前端用既有 `formatDateTimeTW`（`audit_util.js`）。
- **權限**：沿用 `role_required(...)`（`app/auth/decorators.py`）+ 業務層 `_manages`（`app/admin/routes.py`）。功能 A 端點限 `super_admin`；功能 B 端點限 `manager`,`super_admin` 且過 `_manages`。
- **回傳格式**：業務層一律 `jsonify(status="ok"/"error", message=...)`（注意 `role_required` 失敗回的是 `{error:...}`，前端沿用既有兩形狀判斷）。
- **不新增第三方套件**。正統 TDD（pytest 後端；前端純邏輯若有再 node --test）。
- **不改 P2-b① 鎖定演算法**；解鎖/封鎖只消費既有資料與既有 revoke 邏輯。

---

# 功能 A：super_admin 資安告警 pane

## A.1 落點與前端
- 經理手機殼 `app/static/js/super_app.js` 新增第 8 個 tab **`security`**（中文標籤「資安」）：於 `TABS`、`LABELS`、`renderPane` dispatch、DOM pane（`<section class="mb-pane" id="mb-pane-security">`）各補一處，容器包 `.mb-admin-embed` 重用新 render 模組。
- 桌面 `app/static/js/admin.js`：super_admin 側邊欄加對應 tab，共用同一 render 模組。
- **新模組** `app/static/js/admin_security.js`，匯出 `renderSecurity(container, ctx)`（`ctx` 含 `onCountChange` 回呼更新徽章，對齊 `admin_accounts.js` 等既有簽名）。

pane 分兩區：

**A1. 目前鎖定中**（讀 `LoginLock` where `locked_until > now`，新到舊）
每列（卡片）顯示：
- key 摘要：`裝置 <device_uid 前 8 碼>… · IP <ip>`（key 格式 `uid|ip`，前端拆解顯示）。
- 鎖到：`formatDateTimeTW(locked_until)`；剩餘：由 `locked_until - now` 算分鐘。
- `lock_count`（第幾次鎖，退避層級）供參考。
- 動作鈕：
  - **[解鎖]** → 二次確認 → `POST /admin/security/locks/<id>/unlock` → 成功後重新載入本區。
  - **[封鎖裝置]** → 二次確認 → `POST /admin/security/locks/<id>/block-device` → 成功後重新載入；若對不到裝置顯示回傳的 message。

**A2. 資安事件**（讀 `SecurityEvent`，最新 50，新到舊）
- 每列：`formatDateTimeTW(created_at)` + `detail`；`acknowledged=false` 者列上標 `mb-dot-bad`（未讀）。
- 區塊頂部 **[全部標為已讀]** → `POST /admin/security/ack` → 成功後全部去除未讀標、`onCountChange(0)`。

## A.2 紅點（不輪詢）
- tab 上用既有 `mb-badge`（`.zero` 自動隱藏）顯示 `unack_count`。
- **掛載時**：`super_app.js` 掛載流程（現為 `refreshStores().then(renderPane)`）額外呼叫一次 `GET /admin/security/overview`（或其回傳的 `unack_count`）設定初始徽章，使經理**未進 pane 也能看到紅點**。這是掛載時一次性請求，非輪詢，符合鐵律。
- 進入 security pane 渲染時再取一次（拿到最新列表與數字）；按「全部已讀」後歸零。

## A.3 後端端點（`app/admin/routes.py`，皆 `@role_required("super_admin")`）
1. **`GET /admin/security/overview`** →
   ```json
   {
     "status": "ok",
     "active_locks": [{"id":.., "device_uid":"..", "ip":"..", "locked_until":"ISO-UTC", "lock_count":1, "fail_count":0, "device_id": 12}],
     "events": [{"id":.., "event_type":"login_lockout", "detail":"..", "created_at":"ISO-UTC", "acknowledged": false}],
     "unack_count": 2
   }
   ```
   - `active_locks`：`LoginLock.query.filter(LoginLock.locked_until > now)`（`locked_until` 取回若 naive 補 UTC 再比，沿用 `lockout.check_locked` 的時區處理）。`device_uid`/`ip` 由 `key.split("|",1)` 拆；`device_id` = 由 `device_uid` 查 `Device.client_uid` 得（供前端「封鎖」判斷是否可行，對不到給 `null`）。
   - `events`：`SecurityEvent.query.order_by(created_at.desc()).limit(50)`；`acknowledged = acknowledged_at is not None`。
   - `unack_count`：`SecurityEvent.query.filter(acknowledged_at.is_(None)).count()`。
2. **`POST /admin/security/ack`** → 把所有 `acknowledged_at IS NULL` 的事件設 `acknowledged_at=now(UTC)`、`acknowledged_by=current_user().id`；回 `{status:"ok", unack_count:0}`。用單一 `UPDATE ... WHERE acknowledged_at IS NULL`（避免逐列）。
3. **`POST /admin/security/locks/<int:lock_id>/unlock`** → `db.session.get(LoginLock, lock_id)`；不存在回 404；存在則 `db.session.delete(row)`（等同 `clear_attempts` 語意，key 立即可再登入）；回 `{status:"ok"}`。
4. **`POST /admin/security/locks/<int:lock_id>/block-device`** → 取 lock；`uid = key.split("|",1)[0]`；若 `uid in ("", "-")` 或查無 `Device.filter_by(client_uid=uid)` → 回 `{status:"error", message:"此鎖定無對應裝置（可能為 seed 期或無裝置 cookie）"}`, 400；否則對該 Device 執行**與既有 `POST /admin/devices/<id>/revoke` 相同的撤銷邏輯**（`is_revoked=True`、`is_approved=False`；抽共用函式或直接比照），回 `{status:"ok"}`。撤銷後該裝置需重新綁定碼核准才能復用。

> **不刪 lock 本身**：封鎖裝置後鎖定列可留待自然到期或另行解鎖；重點是裝置已撤銷。（實作可順帶解鎖，屬 UX 細節，plan 決定；預設**不**順帶解鎖以免語意混淆。）

## A.4 資料模型
**無 schema 變更**——`SecurityEvent`（含 `acknowledged_at`/`acknowledged_by`）與 `LoginLock` 皆 P2-b① 既有。本功能只新增讀取/更新路徑。

---

# 功能 B：帳號軟刪除（主管 + 經理）

## B.1 資料模型
- `app/models/user.py` 的 `User` 新增：
  ```python
  deleted_at = db.Column(db.DateTime, nullable=True)  # 非 None = 已軟刪除（已離職）
  ```
  （型別與既有 `User.created_at` 一致採 naive `db.DateTime`，寫入用 `datetime.now(timezone.utc)`；與 P2-b① model 時區慣例一致。）
- **migration**：`flask db migrate` 只加 `users.deleted_at` 一欄；檢查無夾帶無關 diff。

## B.2 後端端點
**`POST /admin/users/<int:user_id>/delete`**（`@role_required("manager","super_admin")`）
- 取 `target = db.session.get(User, user_id)`；不存在回 404。
- 守門（與 `set_user_active` 停用一致）：
  - `target.id == actor.id` → 400 `cannot delete self`。
  - 不能刪最後一位在職 super_admin（沿用 `set_user_active` 的 `others==0` 檢查邏輯）。
  - `not _manages(actor, target)` → 403 `forbidden`（主管只能刪本店 employee）。
- 效果：`target.deleted_at = now(UTC)`；`target.active = False`（雙保險：所有既有 `active=True` 過濾同時排除）。`commit`。回 `{status:"ok"}`。
- **冪等/防呆**：若 `target.deleted_at` 已非 None，回 `{status:"ok"}`（已刪即成功）或 `{status:"error", message:"帳號已刪除"}`（plan 擇一，預設前者冪等）。

**`GET /admin/users`**（既有）：查詢加 `.filter(User.deleted_at.is_(None))` → 已刪帳號從管理清單消失（故無「復用」誤召回路徑）。

**登入互動**：`_candidate_users`（`app/auth/routes.py:94`）目前 `filter_by(active=True)`；軟刪已設 `active=False` 故已被排除。**為縱深防禦另加** `.filter(User.deleted_at.is_(None))`，避免未來若有人手動改回 active 而漏掉。

**其他既有 active 過濾點**（如 `role_required` 的 `current_user()` 取 active user、最後一位 super_admin 計數）：軟刪設 `active=False`，故行為正確、無需逐一改；`current_user()` 是否也應排除 deleted → 加 `deleted_at IS NULL` 更嚴謹（plan 評估，預設加）。

## B.3 「已離職」標記
- 新增 helper（放 `app/models/user.py` 或 `app/admin/` 共用工具）：
  ```python
  def display_name(user):
      return f"{user.name}（已離職）" if user.deleted_at is not None else user.name
  ```
- **注入點＝建立「user_id→顯示名」map 的地方**（序列化器都經此 map，如 `app/audit/routes.py:89` 的 `_audit_maps`：`{u.id: u.name for u in ...}`）。把該處 value 從 `u.name` 改為 `display_name(u)`。
- 實作時 grep 全 repo 所有 `{u.id: u.name ...}` / name-by-id map 建構點（audit 清單、操作記錄、報帳序列化 `created_by_name`/`audited_by_name`/`last_modified_by_name` 等）逐一改用 `display_name`，使「建立者/稽核者/操作者」姓名在歷史記錄一律顯示「（已離職）」。**列出清單於 plan**（至少：`app/audit/routes.py` name map；其他 serialize 路徑的 name map 建構點）。

## B.4 前端
- `app/static/js/admin_accounts.js` 帳號列（`wk-rowbtns`）在既有「改密碼/錄臉/停用」旁新增 **[刪除]** 鈕（`data-act="delete"`，`wk-btn-danger-soft` 或更醒目）：
  - 點擊 → 二次確認（`confirm` 或既有 toast 確認樣式）→ `api.deleteUser(uid)`（`admin_api.js` 加對應方法 `POST /admin/users/<id>/delete`）→ 成功 `loadList()` 重載（該列消失）+ 提示「已刪除」；錯誤顯示後端 message（自己/最後經理/跨店）。
- 因 `manager_app.js` 與經理端**共用** `admin_accounts.js`，主管端**自動**取得刪除鈕；主管清單本只列本店員工、後端 `_manages` 再守門，範圍自動正確（與現有「停用」鈕同模式）。

---

# 測試策略
- **`tests/test_admin_security.py`**（新）：沿用 `_login_as`/`_base` 模式，直接 seed `LoginLock`/`SecurityEvent` 列。
  - `GET overview`：回傳目前鎖定中的 lock（未鎖/已到期的不列）、事件（最新在前）、`unack_count` 正確。
  - 權限：非 super_admin（manager/employee/accountant）打四支端點皆 403。
  - `ack`：全部未讀 → `acknowledged_at`/`acknowledged_by` 設值、`unack_count=0`；重複 ack 冪等。
  - `unlock`：刪除該 lock（該 key 之後 `check_locked` 為 None）；404 對不存在 lock。
  - `block-device`：撤銷對應 Device（`is_revoked=True`/`is_approved=False`）；key 無對應裝置（uid=`-`）回 400 message。
- **`tests/test_admin_user_delete.py`**（新）：
  - 軟刪：`deleted_at` 設值、`active=False`；`GET /admin/users` 不含該帳號；該帳號 `/auth/verify` 無法登入。
  - 守門：刪自己 400、刪最後一位在職 super_admin 400、主管刪別店/非 employee 403、主管刪本店 employee 成功。
  - 已離職標記：某 user 軟刪後，含其姓名的歷史清單 API 回傳姓名帶「（已離職）」。
- 既有測試不回歸；`.venv/bin/python -m pytest -q` 全綠（基準 586）。

# 範圍外 / YAGNI
- 不做逐筆事件已讀（採一鍵全部已讀）。
- 不做事件日期篩選/分頁（固定最新 50）。
- 不做 Web Push（P2-c 另案）。
- 不做「復原已刪帳號」UI（軟刪後不提供反向操作；若需可日後由 DB/另案處理）。
- 不做硬刪、不做匿名化改指向 placeholder user（採「保留列 + 已離職後綴」）。
- block-device 不順帶解鎖 lock（預設）；解鎖與封鎖為兩獨立動作。

# 介面 / 決策紀錄
- 功能 A 端點：`GET /admin/security/overview`、`POST /admin/security/ack`、`POST /admin/security/locks/<id>/unlock`、`POST /admin/security/locks/<id>/block-device`（皆 super_admin）。
- 功能 B 端點：`POST /admin/users/<id>/delete`（manager+super_admin，守 `_manages`）；`GET /admin/users` 加 deleted 過濾。
- 新前端模組 `admin_security.js`；`admin_accounts.js` 加刪除鈕（主管+經理共用）。
- User schema：加 `deleted_at`。SecurityEvent/LoginLock 無 schema 變更。
- 紅點=未讀事件數（`acknowledged_at IS NULL`），掛載時一次性取數（不輪詢）。
- 決策來源：2026-07-24 brainstorm（落點=新資安pane經理專用／紅點=未讀需已讀／一鍵已讀+解鎖確認／資安block=封鎖裝置／帳號改為新增刪除鈕採軟刪除標已離職／軟刪除開放主管）。
