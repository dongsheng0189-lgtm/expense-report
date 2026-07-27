# Phase 2 P2-c — Web Push 推播（鎖定事件即時通知 super_admin）設計

**日期**：2026-07-27
**分支**：`feat/phase2-security`（續疊，不 merge）
**上游 spec**：`docs/superpowers/specs/2026-07-23-phase2-security-design.md`（§L3「Web Push 推播（加值層）」、§6「P2-c 推播」）

## 1. 目的與範圍

在既有告警底層（P2-b② 的 `SecurityEvent` 表 + super_admin「資安」pane）之上，加一層 **Web Push 推播**：登入鎖定觸發時，即使 super_admin 沒開 app，也能在已授權的裝置即時收到通知。

- **接收者**：`super_admin`（經理）。與資安 pane 一致（`role_required("super_admin")`）。
- **觸發**：任何 `SecurityEvent` 寫入即推（目前唯一事件類型 = `login_lockout`，由 `app/security/lockout.py` 於連續失敗達門檻時寫入）。
- **app 內告警永遠是底**；推播是 **opt-in 加值**（super_admin 在資安 pane 主動開啟才有）。
- **無第三方**：VAPID 金鑰自產，直接對 push 服務端點送。

**YAGNI（本案不做）**：事件類型選擇開關、靜音時段、多接收者角色、manifest icons 重整。

## 2. 資料流

```
登入第 5 次失敗
  → lockout.record_failure：寫 SecurityEvent(login_lockout) + commit（既有）
  → 新增：webpush.notify_lockout(...) → executor.submit(...)   ← fire-and-forget，不擋登入回應
背景執行緒（新 app_context，不共用請求 session）：
  → 撈所有 super_admin 的 PushSubscription
  → 逐一 webpush()（VAPID 簽章、短逾時）
  → push 服務回 404/410（訂閱已死）→ 刪該列
super_admin 裝置（已加主畫面 + 已訂閱）：
  → sw.js 'push' 事件 → showNotification
  → 'notificationclick' → 聚焦/開 app 資安 pane
```

## 3. 決策

- **送出方式 = 背景執行緒 fire-and-forget**（沿用 `app/images/image_utils.py` 既有 module-level `ThreadPoolExecutor` 模式）。鎖定罕見、量極小；登入回應不等推播，對外 HTTPS 呼叫在背景跑。
- **範圍極簡**：只推 `login_lockout`（即「任何 SecurityEvent 寫入即推」，目前只有這一種），資安 pane 一個開關訂閱，死訂閱自動清。
- **依賴 = `pywebpush`**（純 Python，含 py-vapid 簽章 + payload 加密；連帶 `requests`/`cryptography`）。不手刻 ECE 加密。
- **VAPID 金鑰走 env**：`VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` / `VAPID_SUBJECT`（`mailto:`）。沿用「機密走 Zeabur env」慣例，金鑰自產一次。
- **未設金鑰 → 推播自動關閉**：訂閱端點回 feature-off、前端隱藏開關、`notify_lockout` 直接 no-op。dev 無金鑰即可跑，測試全綠、app 告警不受影響。
- **不改 manifest**（`icons:[]` 維持）：推播能運作；通知/安裝外觀較陽春列為待辦，不阻塞本案。

## 4. 資料模型（新表 + alembic migration）

`PushSubscription`：
- `id`（PK）
- `user_id`（FK `users.id`，not null）
- `endpoint`（Text，**unique**）
- `p256dh`（Text，not null）
- `auth`（Text，not null）
- `created_at`（DateTime，UTC）

訂閱以 `endpoint` upsert（同裝置重訂只更新 keys / user）。

## 5. 後端

新模組 `app/push/webpush.py`：
- `push_enabled()` → 依 VAPID env 三值是否齊全。
- `send_to_super_admins(title, body, url)` → 在 module-level `ThreadPoolExecutor` 內：開新 app_context、撈 super_admin 訂閱、逐一 `webpush(...)`（短逾時 `timeout`）；`WebPushException` 且 status ∈ {404, 410} → 刪該訂閱列（新 session、獨立 commit）；其他例外只記 log。
- `notify_lockout(detail)` → 未 enabled 則 no-op；否則組標題/內文（簡短、不揭露多餘細節）+ `url="/"`（app 首頁，super_admin 開啟後導到資安 tab），呼叫 `send_to_super_admins`。

端點（`app/admin/routes.py`，皆 `role_required("super_admin")`）：
- `GET /admin/push/public-key` → `{status:"ok", key: VAPID_PUBLIC_KEY}`；未 enabled → `{status:"disabled"}`。
- `POST /admin/push/subscribe` → body `{endpoint, keys:{p256dh, auth}}` → 對 `current_user()` upsert；未 enabled → 503/feature-off。
- `POST /admin/push/unsubscribe` → body `{endpoint}` → 刪除（僅刪自己的）。

接線：`app/security/lockout.py` 於寫 `SecurityEvent` + commit 之後呼叫 `webpush.notify_lockout(...)`。

依賴：`requirements.in` 加 `pywebpush`（釘版）→ `uv pip compile --generate-hashes --strip-extras` 重鎖 `requirements.txt`。

## 6. 前端

- 新 `app/static/js/push_subscribe.js`：
  - `urlBase64ToUint8Array(base64)` helper（VAPID 公鑰轉 applicationServerKey）。
  - `getPushState()` → 回 `{supported, permission, subscribed}`（查 `Notification`/`serviceWorker`/`pushManager.getSubscription`）。
  - `enablePush()` → 取公鑰 → 要權限 → `reg.pushManager.subscribe({userVisibleOnly:true, applicationServerKey})` → POST `/admin/push/subscribe`。
  - `disablePush()` → `getSubscription().unsubscribe()` + POST `/admin/push/unsubscribe`。
- 資安 pane（`app/static/js/admin_security.js`，`renderSecurity`）加「推播通知 開啟/關閉」開關，處理狀態文案：不支援 / 已被使用者拒絕（denied）/ 未設定（feature-off）/ 已開啟 / 已關閉。
- `sw.js`：
  - `push` 事件 → `showNotification(title, {body, data:{url}})`。
  - `notificationclick` → 聚焦既有 client 或 `openWindow("/")`（app 首頁，super_admin 進資安 tab）。
  - `push_subscribe.js` 加進 `STATIC_URLS`；**bump `CACHE_NAME` → `calc-v82`**。

## 7. 測試

後端（pytest，TDD）：
- `PushSubscription` model + migration。
- 三端點：角色守門（非 super_admin → 403）、subscribe upsert（同 endpoint 更新不新增）、unsubscribe 刪除、未 enabled → feature-off。
- `send_to_super_admins`：**mock `pywebpush.webpush`**，驗證逐訂閱送出；模擬 `WebPushException`(410) → 對應訂閱列被刪；非 super_admin 的訂閱不送。
- lockout 觸發：達鎖定門檻 → `notify_lockout` 被呼叫（mock）；未達門檻的一般失敗 → 不呼叫。
- push 未 enabled（無 VAPID env）→ `notify_lockout` no-op、端點 feature-off。

前端（node --test）：`urlBase64ToUint8Array` 純函式；`getPushState` 在無 `Notification`/`serviceWorker` 時回 `supported:false`（以 stub 注入）。

## 8. 誠實限制 / 上線前提

- **iOS**：需經理 iPhone「加到主畫面」的 PWA + iOS 16.4+ 才收得到；沒裝/沒授權 → 退回 app 告警。
- **可現在做完**：後端全部、前端訂閱、桌面 Chrome 端到端。**留給使用者真機**：iOS 加主畫面後的推播實測。
- **上線啟用**：prod 設好 `VAPID_PUBLIC_KEY`/`VAPID_PRIVATE_KEY`/`VAPID_SUBJECT`（自產一次、私鑰保密）；未設則推播靜默關閉、app 告警照常。收斂進 `docs/ops/prod-go-live-checklist.md`。
- manifest `icons:[]` 待辦（通知/安裝外觀），不阻塞本案。
