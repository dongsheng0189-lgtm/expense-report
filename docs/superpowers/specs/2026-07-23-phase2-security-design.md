# Phase 2 安全性強化 — 全盤設計 spec（2026-07-23）

> 承接 Phase 1 已上線的雜支報表系統。本 spec 是**縱深防禦（defense-in-depth）**的整體設計：把新增的「店內限定」與既有的裝置認證、帳號認證、傳輸/伺服器防護，整合成一套層層把關的架構。
> 使用者需求原話：程式只有在**當店**才能用（員工/主管），**經理/會計可到處用**；密碼改 **6 位**；不被駭、不被竊取傳輸資料、不讓人透過網址查到 server，並要我「多想一些」。

## 1. 目標與範圍

**達成**：
- **地點限定**：employee/manager 只能在**本店網路**下使用；accountant/super_admin 不受限。
- **帳號強化**：6 位 PIN（已完成，見 §9）+ 暴力破解防護 + 觸發告警。
- **傳輸/伺服器**：全程 HTTPS、藏原站（外人查不到/連不到真正的 server）、安全 header、CSRF。
- **可觀測**：資安事件（如鎖定觸發）記錄 + 即時提示經理。

**不在本 spec**（後續或不做）：改任務流/計算機幌子/OCR 邏輯；防禦「有核准裝置、人真的在店裡、且知道 PIN 的內部人員」（超出威脅模型）。

## 2. 威脅模型（誠實界定）

**要擋的**：
- 員工下班在家用自己（已核准）的裝置偷看/操作 → L2 地點閘。
- 路人/機器人在網路上掃到 server 亂試 → L0 藏原站 + L1 裝置閘 + L3 暴力破解防護。
- 有人竊聽網路流量取得資料 → L0 全程 TLS。
- 有人靠猜 PIN 硬闖 → L3 rate-limit + 30 分鐘鎖定 + 告警。

**不承諾擋的**（要對齊期待，沒有系統 100% 不可破）：
- 內部人員在店內、用核准裝置、知道 PIN → 本來就是合法使用者。
- 決心極高的攻擊者（VPN 進店網路、實體竊取已登入裝置、供應鏈攻擊）→ 提高成本 + 可偵測，非絕對阻擋。

**設計原則**：多層獨立把關，任一層被繞過，其他層仍在；失敗要**留痕跡**（可偵測），不只是擋。

## 3. 分層架構總覽

一個請求由外到內要層層通過：

```
                 [ 使用者裝置 ]
                       │  HTTPS
        ┌──────────────▼──────────────┐
  L0    │ Cloudflare（專屬網域）         │  藏原站 / TLS / HSTS / WAF / 邊緣 rate-limit
        └──────────────┬──────────────┘
                       │  僅信任來自 CF 的流量（共享密鑰/IP 段）
        ┌──────────────▼──────────────┐
        │ Zeabur 原站（Flask/gunicorn） │
        │  before_request 依序：         │
  L1    │   ① 裝置閘（已核准綁定裝置）      │
  L2    │   ② 地點閘（員工/主管限本店 IP） │  ← 本 spec 新增核心
  L3    │   ③ session/閒置閘 + 帳號認證    │  6位PIN + 暴力破解防護 + 告警 + CSRF
  L4    │   ④ 授權（role_required + 店別） │
        └──────────────────────────────┘
```

**如何一起達成「不讓人回家看到」**：員工在家 = 有 HTTPS、有核准裝置（過 L1）→ 但 **L2 擋掉**（家 IP ≠ 店 IP），連登入都拒 → 進不去。路人 = L0 找不到 server、L1 無裝置、L3 猜不到 PIN。經理/會計 = L2 豁免、到處用。

## 4. 各層詳細設計

### L0 — 邊緣 / 傳輸（Cloudflare + Zeabur）
- **專屬網域掛 Cloudflare**（使用者將申請），DNS proxied（橘雲）→ 對外只露 Cloudflare IP，**Zeabur 原站網址不外露**（藏原站）。
- **全程 HTTPS**：Cloudflare 邊緣 TLS；原站也走 TLS（Full/Strict）。
- **只信任來自 Cloudflare 的流量**：原站驗證請求確實經過 CF——用「Cloudflare → 原站」的**共享密鑰 header**（在 CF 設一個自訂 header，原站 `before_request` 檢查；不符即 403）或限制原站只收 CF IP 段。**未經 CF 的直連一律拒**——這是「藏原站」與「L2 IP 判斷不被偽造」的關鍵。
- **安全 header**（原站回應統一加，或 CF Transform Rules）：`Strict-Transport-Security`(HSTS)、`Content-Security-Policy`(CSP，鎖同源 + 必要來源)、`X-Content-Type-Options: nosniff`、`Referrer-Policy`、`Content-Security-Policy: frame-ancestors 'none'`（防點擊劫持）。
- **邊緣 WAF / rate-limit**：Cloudflare 免費方案的基本 WAF + 對 `/auth/*` 設邊緣 rate-limit（L3 的外層）。
- 實作：Flask 端用 `flask-talisman` 或自寫 `after_request` 加 header + HSTS；`ProxyFix`/自寫只信任 CF 的 real-IP 解析（見 L2）。

### L1 — 裝置綁定（既有，維持 + 小檢視）
- 現況：`device_uid` cookie（httponly/secure/SameSite=Lax/10 年）+ `is_device_authorized()`（approved、未 revoked、bound user active、store active；fingerprint 永不認證）。裝置綁到店（`store_id`）。
- 本 spec **不改核心**，只檢視：綁定碼發放/核准流程無明顯弱點；cookie 在 prod 為 secure（`SESSION_COOKIE_SECURE=true` 已設）。

### L2 — 地點閘（本 spec 新增核心，方案①：IP 白名單）
- **資料模型**：`Store` 新增 `allowed_ips`（存一組 IP/CIDR，如 TEXT/JSON；可多個）。
- **真實 client IP 取得**：只信 `CF-Connecting-IP`（Cloudflare 提供的原始 client IP），且**只在確認請求來自 CF 時採信**（見 L0 共享密鑰）；否則視為不可信、拒絕。**絕不**直接信 `X-Forwarded-For` 最左值（可偽造）。
- **守門邏輯**（`app/auth/gates.py` 新增 `_location_gate`，排在 session 閘之後、需已知使用者角色）：
  - 已登入使用者角色為 **employee/manager** → 取真實 client IP，比對其所屬店的 `allowed_ips`；不符 → 擋（回 `location_blocked`，前端顯示「請於店內使用」友善畫面）。
  - 角色為 **accountant/super_admin** → **直接放行**。
  - **登入時（`/auth/verify`）同步檢查**：employee/manager 從非本店 IP 認證成功 → 拒發 session（不能在店外建立員工/主管 session）。
- **維護 IP（處理動態 IP）**：
  - super_admin 在**店別管理**（重用已建的手機/桌面店別 pane）維護每店 `allowed_ips`。
  - **一鍵「把目前這條網路設為本店 IP」**（限 super_admin，人在店裡點一下 → 抓當下 `CF-Connecting-IP` 寫入該店）——因 super_admin 不受地點限制，可從店內操作；避免手打 IP。
- **注意**：使用者需先驗證店對外 IP 的**穩定度**與**是否 CGNAT 共享**（見 §7）。若某店為 CGNAT/高度動態，該店改用「店內輪動碼」等替代（未來擴充，非本期）。

### L3 — 帳號 / session（強化重點）
- **6 位 PIN**：已完成（§9）。登入為「只輸 PIN、系統比對出使用者」→ PIN 即憑證，暴力破解防護尤其關鍵。
- **暴力破解防護**（**決策：Postgres 做 app 層鎖定 + Cloudflare 邊緣 rate-limit 外層**）：
  - 記錄失敗嘗試（key = 裝置 `device_uid` + client IP）。
  - **連續失敗 5 次 / 10 分鐘 → 鎖定 30 分鐘**（指數退避：再犯拉長）；鎖定期間 `/auth/verify` 一律拒。
  - 儲存在 **DB（Postgres）**，跨 gunicorn worker 共享（現有 `flask-limiter` 是 `memory://`、多 worker 失效 → 改 DB-backed，或對登入自寫 DB 計數器）。
- **鎖定告警給 super_admin**（決策）：
  - **App 內告警**（底層，必做）：鎖定/可疑事件寫入新的 `SecurityEvent` 表；super_admin 端（桌面工作台 + 手機殼）顯示「資安事件」列表 + 未讀紅點/計數。
  - **Web Push 推播**（加值層，納入本 spec）：super_admin 裝置授權通知後，觸發鎖定即時推播（就算沒開 app）。用 PWA 既有 `sw.js` + **VAPID 金鑰（自產、無第三方）**；`sw.js` 加 `push` 事件處理。**iOS 限制**：需「加到主畫面」的 PWA + iOS 16.4+；Android/桌面 Chrome 正常。推播為 opt-in（授權才有），app 內告警永遠是底。
- **CSRF**（決策）：維持 `SameSite=Lax`，再對「會改資料的 POST/PATCH/DELETE」加一道 **CSRF token（同源 double-submit 或自訂 header 驗證）**。同源 JSON API，成本輕。
- **session**（既有，維持）：cookie httponly/secure/SameSite=Lax、`PERMANENT_SESSION_LIFETIME=35min`、閒置 30 分鐘逾時（滑動續命）。prod `SECRET_KEY` 已強制非預設值。

### L4 — 授權（既有，維持）
- `role_required(*roles)` 逐路由；店別範圍（員工/主管本店、經理跨店）。本 spec 不改，僅確認 L2/L3 新增不破壞既有守門。

### Cross-cutting（縱深其他面向）
- **`/dev/*` 捷徑 + `E2E_LOGIN_BYPASS`**：prod（`APP_ENV=production`）一律關閉、路由不註冊——**本 spec 要加測試/啟動檢查明確保證**。
- **機密管理**：Gemini/R2/SECRET_KEY 等走 Zeabur 環境變數（`.env` 已清、被 gitignore）；`SECRET_KEY` prod 強制非預設（已有）。
- **依賴掃描/更新**：加 `pip-audit`/Dependabot 之類（CI 或定期）。
- **審計日誌**：既有操作記錄保留；資安事件新表。
- **備份**：Zeabur PostgreSQL 定期備份策略（確認/設定）。

## 5. 資料模型變更（新增）
- `Store.allowed_ips`：TEXT/JSON，一組 IP/CIDR。
- `SecurityEvent` 表：`id, type(lockout/…), actor_hint(device_uid/ip), store_id?, detail, created_at, acknowledged_by?, acknowledged_at?`。
- `LoginAttempt`（或沿用 limiter DB 表）：記失敗嘗試供鎖定判斷（key、count、window、locked_until）。
- `PushSubscription` 表：super_admin 的 Web Push 訂閱（endpoint、keys、user_id）。
- 皆走 alembic migration。

## 6. 實作分階段（decompose → 各自 writing-plans）

本設計較大，實作拆成可獨立驗證的階段，各自出 plan：

- **P2-a 地點閘（L2）**：`Store.allowed_ips` + real-IP(CF) + `_location_gate` + verify 檢查 + 店別管理維護 UI + 一鍵設 IP + 友善擋畫面。（核心，先做）
- **P2-b 帳號強化（L3）**：DB-backed 登入鎖定（5/10min→30min）+ `SecurityEvent` + super_admin app 內告警 UI + CSRF。
- **P2-c 推播（L3 加值）**：VAPID + `PushSubscription` + `sw.js` push handler + 鎖定觸發推播。
- **P2-d 邊緣/傳輸（L0）**：Cloudflare 設定（藏原站/WAF/邊緣 rate-limit）+ 原站「只信 CF」驗證 + 安全 header/HSTS/CSP。（部分是 Cloudflare 後台設定 + 部分 Flask）
- **P2-e 收尾**：`/dev` prod 關閉保證測試、依賴掃描、備份確認。
- **（已完成）6 位 PIN**：分支 `feat/security-pin-6digit`（commit 23cf6ab），併入時一併。

順序建議：先 **P2-d 地基（Cloudflare/real-IP）** 或與 **P2-a** 併行（P2-a 的 IP 判斷依賴 P2-d 的 real-IP/CF 信任），再 P2-b → P2-c → P2-e。

## 7. 待使用者確認/驗證的外部項（實作前）
- **店對外 IP 穩定度**：店內 WiFi 查 IP、隔幾天再查；或問 ISP 有無固定/靜態 IP。
- **是否 CGNAT/共享 IP**：店內查到的 IP vs 路由器 WAN IP，不一致 = 被 CGNAT（白名單會誤放行他人、IP 更會變）。
- **Cloudflare**：申請專屬網域、DNS 掛 CF（proxied）、規劃「只信 CF」的共享密鑰。
- **iOS 推播**：經理的 iPhone 需「加到主畫面」+ iOS 16.4+ 才收得到 Web Push。

## 8. 誠實的限制
- IP 白名單擋得住「隨手在家看」，擋不住「VPN 進店網路」或「CGNAT 下同 IP 的他人」——對本威脅模型足夠，但非絕對。
- Web Push 在 iOS 需安裝 PWA；沒安裝/沒授權則退回 app 內告警。
- 「不被駭」= 大幅提高門檻 + 可偵測 + 可止血，非保證不可破。

## 9. 決策紀錄（本次 brainstorm，2026-07-23）
- 地點方案 = **① IP 白名單**（非 GPS/BLE/LAN 探測——後三者對 PWA 不可行或較弱，已評估）。
- **Cloudflare 在前 + 專屬網域**：藏原站 + real-IP(CF-Connecting-IP) + 邊緣 WAF。
- 密碼 **4→6 位**（已實作於 `feat/security-pin-6digit`）。
- 暴力破解：**Postgres app 層鎖定 + CF 邊緣 rate-limit**；**5 次/10 分 → 鎖 30 分**，指數退避。
- 鎖定告警：**app 內告警（底）+ Web Push 推播（加值，納入 spec）**。
- CSRF：SameSite=Lax + token/double-submit。
- 角色分流：employee/manager 限本店；accountant/super_admin 到處用（L2 豁免，仍要裝置+PIN）。
