# Prod 上線安全檢查清單（Phase 2）

部署到正式環境前逐項確認勾選。散落在 Phase 2 各階段的「上線才設定」項目收斂於此，避免漏設。
相關設計：`docs/superpowers/specs/2026-07-23-phase2-security-design.md` 及各 P2-* spec。

## Cloudflare / 藏原站
- [ ] 專屬網域申請完成、DNS 指向 CF。
- [ ] CF Transform Rule 對「CF→原站」加共享密鑰 header；原站設 `CLOUDFLARE_SHARED_SECRET`（= 啟用 `_cloudflare_only`，非經 CF 的直連被擋）。
- [ ] 確認真實 client IP 來自 `CF-Connecting-IP`（`app/security/edge.py`）。

## 傳輸安全
- [ ] `SESSION_COOKIE_SECURE=true`（cookie 僅走 HTTPS）。
- [ ] `HSTS_ENABLED=true`（CF + HTTPS 就緒後才開，避免本機被釘 HTTPS）。
- [ ] CSP 由 Report-Only 切 enforcing —— **先真機 QA**：R2 縮圖若跨網域 `<img src>` 要把該網域加進 `img-src`；`style-src 'unsafe-inline'` 因現有大量 inline style 需保留（見 `app/security/edge.py` 註記）。

## 地點閘（IP 白名單）
- [ ] `LOCATION_GATE_ENABLED=true`。
- [ ] super_admin 已為**每一間店**設好 `allowed_ips`（fail-closed：未設 IP 的店，其 employee/manager 會全被擋）。

## CSRF
- [ ] 一般情況免設定（`_csrf_gate` 自動比對 `request.host`）。
- [ ] 僅當 CF/Zeabur 改寫 Host 或有多網域時，設 `CSRF_TRUSTED_ORIGINS=<公開網域 host>`（逗號分隔；**填 host，勿帶 scheme**）。

## 密鑰
- [ ] `SECRET_KEY` 已設安全值（prod 用 dev 預設值 `dev-insecure-key` 會拒啟動）。

## 備份（Zeabur PostgreSQL）
逐步 runbook 見 `docs/ops/postgres-backup-restore-drill.md`（含 DATABASE_URL 改內部參照、抽驗清單、pg_dump 安全網）。
- [ ] `DATABASE_URL` 改用內部參照 `${postgresql.DATABASE_URL}`（棄對外 IP；程式已自動把 `postgres://` 正規化成 `postgresql://`，不會再踩 scheme 啟動雷）。
- [ ] Zeabur PostgreSQL 自動備份已開啟。
- [ ] 確認備份頻率 / 保留天數符合需求。
- [ ] **已做過至少一次還原演練**（還原到 scratch DB → 抽驗筆數 → 刪除；備份能還原才算數）。

## 依賴
- [ ] 上線前 `bash scripts/audit.sh` 無未處理的高風險 CVE（有 CVE 則評估升版或接受風險）。

## P2-c Web Push 推播
- [ ] 產生 VAPID 金鑰（一次）：`uv run --no-project --with pywebpush -- vapid --gen`；取 applicationServerKey：`... vapid --applicationServerKey`
- [ ] Zeabur 設 `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` / `VAPID_SUBJECT`（私鑰保密、勿進 git）；未設則推播靜默關閉、app 告警照常。
- [ ] 經理 iPhone：Safari 開站 → 分享 → 「加到主畫面」→ 開 app → 資安 pane 開啟推播（iOS 16.4+）。
- [ ] 真機驗證：故意連續登入失敗觸發鎖定 → 經理裝置收到推播 → 點通知開資安 pane。
