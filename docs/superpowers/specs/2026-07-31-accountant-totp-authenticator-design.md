# 會計專屬 Authenticator（TOTP）登入設計

日期：2026-07-31
狀態：設計已與使用者確認，待寫 plan

## 問題／目標

會計是**跨店、用自己的裝置**登入，現行「暗號 → PIN + 偷擷臉 + 裝置綁定」的臉辨識對會計不合適、也不夠強。改成讓**會計用 Microsoft Authenticator（標準 TOTP，RFC 6238；Google Authenticator/Authy 也通用）** 的動態碼取代臉，更安全。

**只有會計**走這條；其他角色（員工/主管/經理）維持原本 PIN+臉不變。

## 使用者已確認的決策

- **範圍**：只有 `accountant` 走 TOTP。
- **專屬暗號**：會計用**另一組暗號 `0 / 6 4 =`**（計算機序列＝`0/64`，因無 AC 清除故完整雜湊）啟動會計登入。一般 `078*2` 仍走 PIN+臉，給其他角色。
- **會計只能走 TOTP**：設好 TOTP 後，一般 `078*2`+臉的路**對會計不生效**（會計帳號不進臉登入的比對池）。
- **經理設定/重設**：經理在帳號頁對會計帳號「設定驗證器」（產密鑰+QR 給會計掃）、「重設驗證器」（掉手機時換新、舊失效）。權限比照重設密碼（super_admin）。
- **不做備援碼**：掉手機找經理重設即可。
- **會計閒置登出 30 分鐘**（其他角色維持 15 分）。
- **裝置綁定仍要**（會計裝置仍需經理核准）；只是把「臉」換成「動態碼」。
- **動態碼連錯**沿用剛上線的「連錯 5 次永久鎖、只有經理能解」（會計動態碼錯也計入同一把鎖）。

## 架構與元件

### 1. 資料：`User.totp_secret_enc`（加密存放）

- `User` 加欄位 `totp_secret_enc`（`String`/`Text`, nullable）存**加密後**的 base32 密鑰（**非明碼**）。**需 alembic migration 加欄位**（這份要動 schema）。
- `totp_secret_enc IS NOT NULL` = 該會計已設定驗證器、可 TOTP 登入。
- **加密**：TOTP 密鑰必須可還原（驗碼用），故用**對稱認證加密 Fernet**（`cryptography.fernet`，該套件已裝）。存的是 Fernet 密文；驗碼/顯示時才在記憶體解密。DB 外洩也拿不到明碼密鑰。

### 2. 加密金鑰與 crypto helper

- config 加 `TOTP_ENCRYPTION_KEY`（Fernet 金鑰，urlsafe base64 32 bytes；`Fernet.generate_key()` 產、prod 設環境變數、保密）。
- 新 helper（如 `app/security/totp_crypto.py`）：`encrypt_secret(base32)->str`、`decrypt_secret(cipher)->base32`，金鑰讀自 `TOTP_ENCRYPTION_KEY`。
- **未設金鑰時**：TOTP 設定/驗證停用（比照 push 沒 VAPID 就停用）——`totp_enabled()` 檢查金鑰有值；設定端點未設金鑰回明確錯誤、驗證端點視同無會計可驗。prod 啟用前須設好此金鑰。

### 3. 依賴

- 加 `pyotp`（產密鑰/驗碼/產 `otpauth://` provisioning URI）。
- 加 QR 產生：用 `segno`（純 Python 無相依）或 `qrcode`（需 Pillow，已裝）——擇一，產 QR 成 data URI 給前端顯示。
- **加密用 `cryptography.fernet` 已裝、不需新增**。
- 走專案既有 uv 流程更新 `requirements.in`/`.txt`（`uv pip compile --generate-hashes`）。

### 4. 兩組暗號與前端路由

- config 加 `ACCOUNTANT_TRIGGER_CODE`（預設 `"0/64"`）。
- `app/web/routes.py` `_secret_hash()`：在 seed/已核准時，除了現有 `secret_hash`（一般），再算並下發**會計暗號的 hash**（如 `accountant_secret_hash`）。
- `app/static/js/main.js`：按 `=` 時，先比對一般 hash（→ 現有 `openAuth` 走 PIN+臉），再比對會計 hash（→ 開**會計登入變體**：PIN+動態碼、不擷臉）。6 秒窗與清空邏輯不變。
- ⚠️ 兩組 hash 都下發到頁面＝與現有單組同樣的 obscurity 模型；真正把關仍是 PIN+TOTP+裝置。

### 5. 會計登入變體（前端 `app/static/js/auth.js`）

- 新增一個登入變體（或 `openAuth` 加 `mode` 參數）：**沒有 video/相機**，欄位＝6 碼 PIN + 6 碼動態碼（`inputmode=numeric`），送出到會計驗證端點。
- 成功後照現有 `showReconcilePanel(identity)`（會計面板）路由。
- 失敗訊息維持中性（不揭露機制），失敗計入鎖定（永久鎖）。

### 6. 驗證（後端 `app/auth/routes.py`）

- **一般 `/auth/verify`**：把會計排除在比對池外——`_candidate_users()`（或該處）**過濾掉 `role == "accountant"`**，落實「會計只能走 TOTP」。
- **新增會計 TOTP 驗證**：新端點 `POST /auth/verify-totp`（或 `/auth/verify` 加 `method=totp` 分支）：
  - 收 `{password, code}`（無 face）。
  - 走同一把 lockout key（`check_locked`/`record_failure`/`clear_attempts`）＋裝置閘（before_request 既有）。
  - 候選＝**只有 `role=="accountant"` 且 `totp_secret_enc` 有值**的帳號；先過 `check_password`，再**解密 `totp_secret_enc` 得 base32**、`pyotp.TOTP(secret).verify(code, valid_window=1)`（容 ±1 時間步防時鐘偏移）。
  - 命中唯一帳號 → `clear_attempts` + `login`；密碼對但碼錯 → 計失敗；查無 → 計失敗。維持中性回應。
  - 未設 `TOTP_ENCRYPTION_KEY` 時視同無會計可驗（不 500）。
  - 地點閘對會計本就豁免（不變）。

### 7. 設定／重設驗證器（後端 + 前端）

- **後端** `POST /admin/users/<id>/totp/setup`（`@role_required("super_admin")`；target 必須 `role=="accountant"`，否則 400；未設 `TOTP_ENCRYPTION_KEY` → 回明確錯誤）：
  - 產新 base32 密鑰、**Fernet 加密後**覆蓋 `user.totp_secret_enc`（重設即換新、舊失效）。DB 只存密文。
  - 回 `provisioning_uri`（用**明碼** base32：`pyotp.totp.TOTP(secret).provisioning_uri(name=帳號名, issuer_name="雜支系統")`，明碼只在此回應/QR 出現一次、不落 DB）與 **QR data URI**。
- **前端** 帳號頁（`app/static/js/admin_accounts.js`，isSuper）：會計那列多一顆「**設定/重設驗證器**」→ 呼叫端點 → 彈窗顯示 **QR**（給會計用 Microsoft Authenticator 掃）＋密鑰文字備援。純顯示、關閉即可。
- 主管（manager）無此鈕（主管本就不能建/管會計）。

### 8. 角色專屬閒置登出（`app/auth/gates.py` `_idle_gate`）

- 加 config `ACCOUNTANT_IDLE_MAX_SECONDS`（預設 `1800`＝30 分）。
- `_idle_gate`：登入者 `role=="accountant"` 用 1800，其餘用現有 `IDLE_MAX_SECONDS`（900＝15 分）。其餘閒置邏輯不變。
- （重驗 PIN 鎖 `REAUTH_LOCK_ENABLED` 現為關閉，不受影響。）

### 9. 建會計帳號免臉

- `create_user`（`app/admin/routes.py`）與 `approve_device` new_user 分支：`role=="accountant"` 時**不要求錄臉**（`REQUIRE_FACE_ON_CREATE` 對會計跳過），因為會計改用 TOTP。建立後由經理「設定驗證器」給 QR，會計掃了才登得進。
- 其他角色的必錄臉不變。

## 上線／既有資料

- 現有會計帳號目前有臉。部署後：經理對其「設定驗證器」→ 會計掃 QR → 改用專屬暗號登入。臉登入路對會計即失效（第 6 點排除）。舊 `face_encoding` 留著無害（不用管）。
- 會計在設好 TOTP 前登不進（沒有臉路可退），故經理需先設定。

## 測試

- 一般 `/auth/verify`：會計帳號**不在**比對池（即使密碼+臉都對也不放行會計）。
- `/auth/verify-totp`：密碼+正確動態碼 → ok 且路由會計；密碼對碼錯 → 失敗且計鎖定；未設 totp_secret_enc 的會計 → 不放行；非會計角色 → 不在此池。
- `verify(code)` 容 ±1 window；過期碼不過。
- **加密**：`encrypt_secret`/`decrypt_secret` round-trip 正確；DB 存的 `totp_secret_enc` 是**密文**（≠ 明碼 base32、無法直接當密鑰用）；用該密文解回的 base32 能驗過對應動態碼。
- `/admin/users/<id>/totp/setup`：super_admin 對會計 → 回 provisioning_uri+QR、DB 存**密文**；對非會計 → 400；非 super_admin → 403；重設會換新 secret（舊碼失效）；未設金鑰 → 明確錯誤。
- 閒置：會計 900<idle<1800 不被登出、>1800 才登出；其他角色 >900 就登出。
- 建會計免臉：`create_user` role=accountant 無 face → 成功（不回 face_required）；其他角色無 face 仍被擋。
- 前端：會計登入變體無 video、送 code；node 測試綠。

## 影響檔案（預估）

- `app/models/user.py` + migration：`totp_secret_enc`。
- `app/security/totp_crypto.py`（新）：Fernet `encrypt_secret`/`decrypt_secret` + `totp_enabled()`。
- `requirements.in/.txt`：`pyotp` + QR 套件（Fernet 用已裝的 `cryptography`）。
- `app/config.py`：`ACCOUNTANT_TRIGGER_CODE`、`ACCOUNTANT_IDLE_MAX_SECONDS`、`TOTP_ENCRYPTION_KEY`。
- `app/web/routes.py`：下發第二組 hash。
- `app/auth/routes.py`：一般 verify 排除會計 + 新 `verify-totp`。
- `app/auth/gates.py`：角色專屬閒置。
- `app/admin/routes.py`：`totp/setup` 端點 + 建會計免臉。
- `app/static/js/main.js`：第二暗號路由。
- `app/static/js/auth.js`：會計登入變體（PIN+code 無相機）。
- `app/static/js/admin_accounts.js` + `admin_api.js`：設定/重設驗證器鈕 + QR 彈窗。
- `app/static/sw.js`：bump。
- 對應測試 + （可能）新 QR/pyotp 的輕量整合測試。

## 非目標

- 不做備援碼。
- 不對員工/主管/經理啟用 TOTP（他們維持 PIN+臉）。
- 不做金鑰輪替機制（換 `TOTP_ENCRYPTION_KEY` 需經理對每個會計重設驗證器；列未來加強）。
- 不改動剛上線的永久鎖/會計核銷 4 項/其他既有行為。
