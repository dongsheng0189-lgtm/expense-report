# Phase 2 P2-a：地點閘（IP 白名單）設計文件

> 分支 `feat/phase2-security`。母 spec `docs/superpowers/specs/2026-07-23-phase2-security-design.md` §L2 已定核心方向（使用者已批准），本文件細化並定案剩餘決策後供 plan/SDD 實作。依賴 P2-d 產出的 `app/security/edge.py`（`get_real_client_ip`/`is_from_cloudflare`）。

## 背景與目標
達成「員工/主管只能在**當店**用，回家不能用」。方案＝**IP 白名單**（母 spec 已評估 GPS/BLE/LAN 探測對 PWA 不可行/較弱而排除；每店固定對外 IP 已由使用者確認、非 CGNAT）。
- **employee / manager**：只能從**本店 `allowed_ips`** 使用；非本店 IP → 擋（連登入都拒）。
- **accountant / super_admin**：**豁免**（roaming，到處用；仍需裝置+PIN）。super_admin 因豁免可從店內設定各店 IP。

## 定案決策（2026-07-24）
- **未設定該店 `allowed_ips` 時＝fail-closed（擋）**：沒設 IP 的店，其 employee/manager 一律擋。對應使用者上線流程「super_admin 先把每店 IP 設好，才開放給主管/員工」，且為較安全預設。super_admin/accountant 不受影響。
- **總開關 `LOCATION_GATE_ENABLED`（config，預設 `False`）**：dev/測試預設關閉（否則既有測試的員工登入會被地點閘擋）；prod 設 `True` 才啟用。閘關閉時所有角色照常。
- **友善擋畫面文案＝「目前無法使用」**（刻意不揭露「地點限制」機制，降低資訊洩漏）。
- **一鍵設 IP＝追加（add）**：`add-current` 把當下真實 IP **追加**進該店清單（去重）；不覆蓋既有；另有「設整組/移除」的維護端點。

## 全域約束（binding）
- **真實 client IP**：一律用 `app/security/edge.py` 的 `get_real_client_ip()`（只信 CF-Connecting-IP 且只在確認來自 CF 時採信）；**絕不**信 `X-Forwarded-For` 最左值。
- **時間/鐵律**：不輪詢；DB 存 UTC。權限沿用 `role_required`。
- **不破壞既有守門**（device gate / idle gate / role_required 範圍）；地點閘為**新增**一層。
- **不新增第三方套件**（IP/CIDR 比對用標準庫 `ipaddress`）。TDD（pytest 後端）。
- 角色字串：`employee`/`manager`（受限）、`accountant`/`super_admin`（豁免）。

## 資料模型
- `app/models/store.py` 的 `Store` 新增：
  ```python
  allowed_ips = db.Column(db.Text, nullable=True)  # JSON 陣列字串，元素為 IP 或 CIDR；None/空=未設定
  ```
- 提供 model 層 helper（存取序列化）：`Store.get_allowed_ips() -> list[str]`（parse JSON，None/壞值回 `[]`）、`Store.set_allowed_ips(list)`（dump JSON）。
- **migration**：只加 `stores.allowed_ips` 一欄。

## IP 比對 helper
`app/security/location.py`（新）：
- `ip_allowed(client_ip: str, allowed: list[str]) -> bool`：用 `ipaddress` 逐項比對——項目為 CIDR（含 `/`）用 `ip_address in ip_network`；否則精確比對。`client_ip` 空/不合法 → `False`。空清單 → `False`（fail-closed）。
- `location_ok_for(user, client_ip) -> bool`：角色為 accountant/super_admin → `True`；employee/manager → `ip_allowed(client_ip, user.store.get_allowed_ips())`（無 store → `False`）。

## 守門
**`app/auth/gates.py` 新增 `_location_gate`（`register_gates` 內，排在 device gate、idle gate 之後）**：
```
若 not LOCATION_GATE_ENABLED → 放行
若 _is_exempt(path) → 放行（沿用既有豁免清單）
若 is_seed_mode() → 放行（bootstrap 期）
user = current_user()；若 None → 放行（未登入交給 verify/其他閘）
若 user.role in (accountant, super_admin) → 放行
# employee/manager：
ip = get_real_client_ip()
若 not location_ok_for(user, ip) → return jsonify(status="location_blocked"), 403
放行
```
> 排在 idle gate 之後：需先有合法 session/user。exempt 與 seed 判斷沿用既有 `_is_exempt`/`is_seed_mode`。

**登入同步檢查（`app/auth/routes.py` `verify()`）**：在人臉/PIN 全部通過、`login(matched)` **之前**加：
```python
if LOCATION_GATE_ENABLED and matched.role in ("employee", "manager"):
    if not location_ok_for(matched, get_real_client_ip()):
        return jsonify(status="location_blocked", message="目前無法使用"), 403
```
> 放在 `store_disabled` 檢查之後、`clear_attempts`/`login` 之前。非本店 IP 的 employee/manager 認證正確也不發 session。**不計入登入鎖定**（非認證失敗；與 need_face_enroll/store_disabled 同類，用純 return 不走 `_fail`）。

## 維護端點（`app/admin/routes.py`，皆 `@role_required("super_admin")`）
- **`POST /admin/stores/<int:id>/allowed-ips`** body `{ips: ["1.2.3.4", "10.0.0.0/24", ...]}` → 驗證每項為合法 IP/CIDR（`ipaddress` 解析，不合法回 400 並指出哪項）→ `store.set_allowed_ips(去重後清單)` → `{status:"ok", allowed_ips:[...]}`。
- **`POST /admin/stores/<int:id>/allowed-ips/add-current`** → `ip = get_real_client_ip()`；ip 空/不合法回 400；否則追加進該店清單（去重）→ `{status:"ok", allowed_ips:[...], added: ip}`。
- **`GET /admin/stores`**（既有）回傳每店資料時**加 `allowed_ips`**（供管理 UI 顯示）。

## 前端
- **店別管理 pane**（桌面 `admin_stores.js` / 手機殼 `super_stores_mobile.js`，兩者對齊）：每店顯示 `allowed_ips` 清單 + 編輯（文字輸入逗號分隔或逐項）+ **[把目前這條網路設為本店 IP]** 鈕（呼叫 add-current）+ 移除單項。super_admin 專用（此 pane 本就 super_admin）。
- **友善擋畫面**：前端 API 層（`admin_api.js`/`app.js` 的通用回應處理）遇 `status:"location_blocked"`（403）→ 顯示全屏友善畫面「目前無法使用」（不揭露原因），並登出/回登入。登入時 verify 回 `location_blocked` → 登入畫面顯示「目前無法使用」。

## 測試策略
- `tests/test_location.py`（新）：
  - `ip_allowed`：精確命中/未命中、CIDR 命中/未命中、空清單 False、壞 IP False。
  - `location_ok_for`：accountant/super_admin 恒 True；employee 命中/未命中；employee 無 store False。
- `tests/test_location_gate.py`（新，`LOCATION_GATE_ENABLED=True` 的 config）：
  - 已登入 employee 從非本店 IP 打任一受管路徑 → 403 `location_blocked`；本店 IP → 放行。
  - accountant/super_admin 從任意 IP → 放行。
  - 閘關閉（預設）→ 全放行（確保既有測試不受影響）。
  - `verify()`：employee 非本店 IP 認證正確 → 403 `location_blocked`、不發 session、不計鎖定；本店 IP → ok。
  - seed mode / exempt path → 放行。
- `tests/test_admin_store_ip.py`（新）：set allowed-ips（含不合法 400）、add-current 追加去重、非 super_admin 403、GET stores 含 allowed_ips。
- 既有 604 測試全綠（閘預設關閉，不影響）。前端純邏輯（IP 清單解析/顯示）若抽 helper 再 node 測。

## 範圍外 / YAGNI
- 不做 CGNAT/動態 IP 的「店內輪動碼」替代（母 spec 標未來擴充）。
- 不做 GPS/BLE/LAN 探測。
- 不做 `/dev/*` + `E2E_LOGIN_BYPASS` 的 prod-off 保證（母 spec 的 Cross-cutting 項，歸 P2-e）。
- 不改既有 device/idle/role 守門。

## 介面 / 決策紀錄
- `Store.allowed_ips`（Text/JSON）+ `get_allowed_ips`/`set_allowed_ips`；migration。
- `app/security/location.py`：`ip_allowed(ip, list)`、`location_ok_for(user, ip)`。
- `LOCATION_GATE_ENABLED` config（預設 False）。
- `_location_gate`（gates.py，device/idle 後）+ verify 同步檢查。
- 端點：`POST /admin/stores/<id>/allowed-ips`、`POST .../allowed-ips/add-current`；`GET /admin/stores` 加 `allowed_ips`。
- 前端：店別管理維護 UI + 一鍵設 IP + `location_blocked` 友善擋畫面（文案「目前無法使用」）。
- 決策：fail-closed（未設即擋）／閘預設關 prod 開／文案「目前無法使用」／一鍵追加不覆蓋。
