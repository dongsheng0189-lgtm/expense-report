# Zeabur 全新 Prod 部署 Runbook（expense-report）

從零把本 repo 部署到 Zeabur 正式環境。repo 已備妥所有部署檔，照著做即可。搭配 `docs/ops/prod-go-live-checklist.md`（上線硬化）與 `docs/ops/p3-prod-test-scripts.pdf`（部署後測試）。

## 0. repo 已就緒（不用改，僅供你了解）
- `Dockerfile`（`zbpack.json` 設 `use_dockerfile:true` → Zeabur 用它建）；vendored `wheels/` 讓 dlib/face_recognition 零編譯。
- `entrypoint.sh`：容器啟動先 `flask db upgrade`（idempotent）再起 gunicorn → **首次部署自動建表，之後自動套 migration**。
- `gunicorn.conf.py`：綁 `$PORT`（Zeabur 注入）、2 workers、120s timeout、log 走 stdout。
- `requirements.txt`（hash-locked）已含 `psycopg2-binary`（Postgres 驅動）、`boto3`（R2）、`pywebpush`。
- Prod 守門：`APP_ENV=production` 且 `SECRET_KEY` 仍是預設/空 → **拒絕啟動**（`app/__init__.py`）。`E2E_LOGIN_BYPASS` 在 production 一律無效、dev 捷徑路由不註冊。

---

## 1. 先在本機產生密鑰（一次）

**SECRET_KEY**（必填、保密）：
```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

**VAPID 金鑰**（Web Push 推播，選用；不設則推播靜默關閉、app 內告警照常）：
```bash
uv run --no-project --with pywebpush -- vapid --gen
uv run --no-project --with pywebpush -- vapid --applicationServerKey   # 取 VAPID_PUBLIC_KEY(瀏覽器用)
```
私鑰（private_key.pem 內容）→ `VAPID_PRIVATE_KEY`；applicationServerKey → `VAPID_PUBLIC_KEY`。**私鑰勿進 git**。

---

## 2. Zeabur 建置步驟

1. **建立新 Project**（選離門市近的區域）。
2. **加 PostgreSQL 服務**（Add Service → Marketplace → PostgreSQL）。建立後到該服務 → **開啟自動備份**（見 go-live 清單，務必做一次還原演練）。
3. **加 App 服務**：Add Service → Git → 選本 repo/branch。Zeabur 偵測 `zbpack.json`/`Dockerfile` 自動建。
4. **設定環境變數**（App 服務 → Variables，見下表）。`DATABASE_URL` 用 Zeabur 變數參照指向 Postgres 服務（例：`${postgres.DATABASE_URL}`，實際變數名以 Zeabur Postgres 服務頁顯示的為準）。
   - ⚠️ **scheme 必須是 `postgresql://`**（SQLAlchemy 2.0 不吃 `postgres://`）。若 Zeabur 給的是 `postgres://…`，改成 `postgresql://…`。
5. **Deploy**：儲存變數後觸發部署。`entrypoint.sh` 會先跑 `flask db upgrade` 自動建表，再起 gunicorn。看 Log 出現 `running database migrations…` → `starting gunicorn…` → `Booting worker` 即成功。
6. **綁定網域**：Zeabur 會給一個 `*.zeabur.app` 網域並自動 HTTPS。自訂網域可稍後綁（見第 5 節硬化）。

### 環境變數表

| 變數 | 必填 | 值 / 說明 |
|---|---|---|
| `APP_ENV` | ✅ | `production` |
| `SECRET_KEY` | ✅ | 第 1 節產生的值（用 dev 預設會拒啟動）|
| `DATABASE_URL` | ✅ | 指向 Zeabur Postgres，scheme 必為 `postgresql://` |
| `SESSION_COOKIE_SECURE` | ✅ | `true`（Dockerfile 已預設，確認未被覆蓋）|
| `OCR_PROVIDER` | ✅ | `gemini` |
| `GEMINI_API_KEY` | ✅ | 你的 Gemini API 金鑰 |
| `GEMINI_MODEL` | ⬜ | 預設 `gemini-3.1-flash-lite`（可留空用預設）|
| `STORAGE_BACKEND` | ✅ | `r2` |
| `R2_ACCOUNT_ID` / `R2_ACCESS_KEY_ID` / `R2_SECRET_ACCESS_KEY` / `R2_BUCKET` / `R2_ENDPOINT` | ✅ | Cloudflare R2 私有 bucket 憑證 |
| `E2E_LOGIN_BYPASS` | ✅留空 | **務必留空**（production 本就無效，仍勿設）|
| `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` / `VAPID_SUBJECT` | ⬜ | 推播（第 1 節）；不設則推播關閉 |
| `CLOUDFLARE_SHARED_SECRET` | ⬜階段 | 上 CF 後才設（啟用 CF-only 閘 + 真實 IP）|
| `HSTS_ENABLED` | ⬜階段 | CF+HTTPS 就緒後設 `true` |
| `LOCATION_GATE_ENABLED` | ⬜階段 | 上 CF 且每店設好 `allowed_ips` 後才設 `true`（fail-closed）|
| `CSRF_TRUSTED_ORIGINS` | ⬜ | 僅多網域/Host 被改寫時設（填 host、勿帶 scheme）|

> **建議上線順序**：先只設「必填」欄位跑起來 → 用系統 → 之後再分階段開 CF / HSTS / 地點閘（見第 5 節）。**地點閘在沒有 CF 時不要開**：沒 CF 時真實 IP 退回 Zeabur 代理 IP，per-store IP 白名單會失準。

---

## 3. 首次啟用（bootstrap 第一位管理者）

首次開站時系統無任何管理者 → 進入 **seed mode**（`app/auth/gates.py:is_seed_mode`）：裝置閘暫時放行，讓你建立第一個帳號。

1. 開 Zeabur 給的網址。
2. 依首次設定流程建立**第一位 super_admin（經理）**帳號 + 核准當前裝置（後端 `/auth/bootstrap`）。設 6 位數密碼。
3. 建立後 seed mode 解除，之後所有裝置都需綁定碼 + 核准才能用。
4. 用該經理帳號登入 → 建立店別、其他帳號、（之後）設 IP 白名單。

> 若首次畫面沒出現建立管理者流程，確認 DB migration 有成功（Log）、且 DB 是全新空庫。

---

## 4. 部署後煙霧測試（5 分鐘）
- [ ] 網址可開、HTTPS 正常。
- [ ] 首次 bootstrap 建立經理成功、可登入。
- [ ] 建一間店、建一個員工帳號、員工可登入。
- [ ] 員工拍一張單 → Gemini 真辨識回摘要/金額/分類/`items`（**這步驗證 GEMINI_API_KEY + R2 存圖**）。
- [ ] 原圖能存取（R2 私有簽名 URL）。
- [ ] Log 無 500 / DB 連線錯誤。

詳細各角色 + 交叉測試腳本見 `docs/ops/p3-prod-test-scripts.pdf`。

---

## 5. 上線硬化（分階段，見 prod-go-live-checklist.md）
- **Cloudflare**：申請網域 → DNS 指 CF → CF Transform Rule 對「CF→原站」加共享密鑰 header → Zeabur 設 `CLOUDFLARE_SHARED_SECRET`（啟用 CF-only 閘、真實 IP 來自 `CF-Connecting-IP`）。
- **HSTS**：CF+HTTPS 就緒後設 `HSTS_ENABLED=true`。
- **地點閘**：`LOCATION_GATE_ENABLED=true` + 經理為**每一間店**設好 `allowed_ips`（未設的店其 employee/manager 全被擋，fail-closed）。
- **推播**：設 VAPID 三變數；經理 iPhone 加主畫面 → 資安 pane 開啟推播。
- **備份演練**：確認 Postgres 自動備份可還原。
- **依賴掃描**：`bash scripts/audit.sh` 無未處理高風險 CVE。

---

## 6. Migration 說明（重要）
`entrypoint.sh` 在**每次容器啟動**跑 `flask db upgrade`。**單一 instance 部署**下最單純、安全（在 head 則 no-op）。
若未來擴成**多 replica**，多容器同時 migrate 理論上會競爭 → 改為：Dockerfile CMD 改回純 `gunicorn`，migration 改用 Zeabur 一次性指令（服務 Terminal 跑 `flask db upgrade`）在部署後手動執行一次。

<!-- 部署管線測試：2026-07-28 驗證 push→Zeabur 自動 build+deploy（此行無任何程式作用）。 -->

