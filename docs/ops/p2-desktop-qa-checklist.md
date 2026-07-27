# Phase 2 本機桌面 QA 逐步清單

在**桌面 Chrome + 本機 Flask（localhost:5001）**就能驗掉的 Phase 2 項目。
真機 iOS 推播、Cloudflare real-IP/地點閘實際擋人等「只能真機/prod」的項目不在此清單。

> 為什麼 localhost 就能驗 Web Push：`localhost` 被瀏覽器視為 **secure context**，
> service worker + push 不用 HTTPS 就能跑；Chrome 會向 Google FCM 建真訂閱，
> 本機 Flask 透過網路送到 FCM → Chrome 收到 → 彈通知。（機器要能連網）

---

## Part 0 — 前置：啟動本機環境（每次驗證前）

### 0.1 產本機 VAPID 金鑰（只需一次，勿 commit）
```bash
mkdir -p ~/vapid-dev && cd ~/vapid-dev          # 放 repo 外，避免誤 commit
uv run --no-project --with pywebpush -- vapid --gen
uv run --no-project --with pywebpush -- vapid --applicationServerKey
# 記下印出的 "Application Server Key = <一長串 base64url>"
```
產物：`~/vapid-dev/private_key.pem`、`public_key.pem`。

### 0.2 設 `.env`（repo 根目錄，已 gitignore）
在 `/home/hirain0126/project/report/.env` 加：
```
VAPID_PUBLIC_KEY=<剛剛的 Application Server Key>
VAPID_PRIVATE_KEY=/home/hirain0126/vapid-dev/private_key.pem
VAPID_SUBJECT=mailto:you@example.com
```

### 0.3 啟動（dev 捷徑登入 + 6 位 PIN 資料庫）
```bash
cd /home/hirain0126/project/report
FLASK_APP=wsgi.py .venv/bin/python -m flask db upgrade
FLASK_APP=wsgi.py SECRET_KEY=dev E2E_LOGIN_BYPASS=true \
  .venv/bin/python -m flask run --port 5001
```
> `E2E_LOGIN_BYPASS=true` 才會註冊 `/dev/login-*` 一鍵登入；prod 一律關。
> 測試帳號 PIN 皆為 `123456`。

---

## Part 1 — P2-c Web Push 推播（本次重點，最需要驗）

1. **Chrome** 開 `http://localhost:5001/dev/login-super`（登入「測試經理」super_admin）。
2. 進 **資安** tab → 「推播通知」卡 → 按 **開啟推播** → 瀏覽器跳權限 → **允許**。
   - ✅ 按鈕變「關閉推播」、提示「鎖定事件會推播到此裝置」。
3. **觸發登入鎖定**（另開一個終端，連打 5 次錯密碼）：
   ```bash
   for i in 1 2 3 4 5; do
     curl -s -X POST http://localhost:5001/auth/verify \
       -H 'Content-Type: application/json' \
       -H 'Origin: http://localhost:5001' \
       -d '{"password":"999999"}'; echo
   done
   ```
   - 前 4 次回 `wrong_password`；第 5 次觸發鎖定寫 `SecurityEvent`。
4. **觀察桌面通知**：應彈出「**資安警示：登入鎖定**／偵測到連續登入失敗…」。
   - 可先把分頁切到背景或最小化，確認「沒盯著 app 也收得到」。
   - **點通知** → 應聚焦回 app（或開新分頁到首頁）。
5. 回資安 tab → **資安事件**列表出現剛剛的 `login_lockout`（未讀紅點）。
6. 按 **關閉推播** → 再觸發一次鎖定（重跑步驟 3）→ **不應**再收到通知。
7. **未設 VAPID 情境**：停掉 server，把 `.env` 的 3 個 VAPID 值清空 → 重啟 →
   資安 tab 推播卡應顯示「未設定 / 不支援」類文案、**app 內告警仍照常**、頁面不報錯。

> 🔧 沒收到通知時：看 **Flask console** 有無 `webpush error` / `webpush failed`。
> 最常見是 VAPID 金鑰路徑/格式不對（確認 `VAPID_PRIVATE_KEY` 是 pem 的**絕對路徑**、
> `VAPID_PUBLIC_KEY` 是 applicationServerKey 那串）。Chrome DevTools →
> Application → Service Workers 可看 sw 是否 activated、Push 是否有訂閱。

---

## Part 2 — 資安告警 pane（P2-b②A，Part 1 已順帶驗大半）

1. 承 Part 1，資安 tab 的「**目前鎖定中**」應列出剛觸發的鎖定列（裝置/IP/剩餘分鐘）。
2. 按 **解鎖** → 確認框 → 該列消失、對應裝置可再登入。
3. 按 **封鎖裝置**（若該列有綁定裝置才 enabled）→ 該裝置需重新綁定核准。
4. **一鍵已讀**：資安事件按「全部標為已讀」→ 未讀紅點歸零。
5. **角色隔離**：另開無痕視窗 `http://localhost:5001/dev/login-manager`（一般主管）→
   **不應**看到「資安」tab。

---

## Part 3 — 帳號軟刪除（P2-b②B）

1. super_admin（或本店主管）在「帳號」pane → 對某帳號按 **刪除** → 確認框。
2. 驗證：該帳號在清單標「（已離職）」、無法再登入、名字對應處顯示「（已離職）」。
3. **取消不送**：按刪除後在確認框按取消 → 不應有任何變更。
4. **跨店守門**：主管不應能刪其他店的帳號。

---

## Part 4 — 重驗 PIN 鎖（二階段閒置鎖）

> 預設閒置門檻 `REAUTH_LOCK_SECONDS=300`（5 分）。為了好測，啟動時改短：
> 在 Part 0.3 的啟動指令前面加 `REAUTH_LOCK_SECONDS=15`。

1. 任一角色登入後，**閒置 >15 秒**不動。
2. 做任一動作（點按鈕/切頁）→ 應跳**全屏 PIN 鎖畫面**（不驗臉、不清 session）。
3. 輸入正確 PIN `123456` → 解鎖回原畫面。
4. 輸入**錯誤** PIN → 記一次失敗（連錯多次會併入 Part 1 的登入鎖定機制）。
5. 若閒置 **>30 分** → 應完全登出（此條較難即時測，知道即可）。

---

## Part 5 — 地點閘擋畫面（P2-a，本機可驗「被擋 UI」）

> 啟動時加 `LOCATION_GATE_ENABLED=true`（預設 false）。本機 IP=127.0.0.1，
> 測試店 allowed_ips 未設 → fail-closed → employee/manager 應被擋。

1. `LOCATION_GATE_ENABLED=true`（加在 Part 0.3 啟動指令）→ 重啟。
2. `http://localhost:5001/dev/login-test`（測試員工）→ 應看到友善擋畫面「**目前無法使用**」。
3. `http://localhost:5001/dev/login-super`（經理）與 `/dev/login-accountant`（會計）→
   **不受影響**、正常進 app（L2 豁免）。
4. super_admin 在店別管理 UI → 對測試店按「**加入目前 IP**」→ 把 127.0.0.1 設進 allowed_ips →
   員工再登入 → 應可進。

---

## Part 6 — CSRF Origin 檢查（P2-b③，快速驗）

1. **跨站 POST 被擋**：
   ```bash
   curl -s -o /dev/null -w '%{http_code}\n' -X POST \
     http://localhost:5001/auth/verify \
     -H 'Content-Type: application/json' -H 'Origin: https://evil.example' \
     -d '{"password":"x"}'
   ```
   - ✅ 預期 **403**（csrf_failed）。
2. **同源 POST 放行**：把上面 `Origin` 改成 `http://localhost:5001` → 應**不是 403**
   （會走正常流程回 `wrong_password`）。
3. **無 Origin 放行（fail-open，交 SameSite=Lax 兜底）**：拿掉 `-H 'Origin: ...'` →
   應**不是 403**。

---

## 驗完後

- ⚠️ **刪掉 `.env` 內的 VAPID 值**（或整個 `.env`）＋ 保管好 `~/vapid-dev/private_key.pem`，勿 commit。
- prod 真正上線的 VAPID 設定、iOS 真機推播 → 見 `docs/ops/prod-go-live-checklist.md` 的 P2-c 段。
- 真機/prod 專屬項目（iOS 推播、CF real-IP、地點閘實際擋外網）不在本清單，需真機/掛 CF 後驗。
