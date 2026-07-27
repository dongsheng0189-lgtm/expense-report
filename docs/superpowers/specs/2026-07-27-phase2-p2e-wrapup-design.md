# Phase 2 P2-e 收尾 設計

- 分支：`feat/phase2-security`（續疊，不 merge）
- 上游 spec：`2026-07-23-phase2-security-design.md`（§6「P2-e 收尾：/dev prod 關閉保證測試、依賴掃描、備份確認」）
- 日期：2026-07-27

## 目標

把 Phase 2 安全強化收尾。三個獨立小項，全部**不依賴 Cloudflare 專屬網域**（CSP enforcing / HSTS 啟用已明確延後到 CF 上線 + 真機 QA）。收尾同時把各階段散落的「prod 上線要設定的旗標」收斂成一份檢查清單，避免部署漏設。

## 項目一：`/dev` 後門 prod 關閉 —— 確認，不寫新碼

現況已達標，本項為**確認**不新增程式碼：

- `app/__init__.py`：`/dev` blueprint 只在 `E2E_LOGIN_BYPASS 為真 且 APP_ENV != "production"` 時註冊（prod 連路由都不存在）。
- `app/dev/routes.py`：每個 route 內另有 `_blocked()`（prod 或未開旗標即 404）第二道鎖。
- `tests/test_dev_bypass.py`：已鎖三個不變式 —— 預設不註冊(404)、prod 即使開旗標也不註冊(404)、dev 開旗標才註冊且可用。

**決策**：既有測試已完整覆蓋此安全不變式，不加冗餘測試（YAGNI）。SDD 執行時複查一次確認無缺口即可。

## 項目二：依賴弱點掃描（pip-audit）

掃已鎖的執行期依賴（`requirements.txt`）有無已知 CVE。因專案刻意鎖版+hash（避免 image 重建漂版），掃描的角色是「已鎖版本若爆 CVE 就告警，讓維護者有意識決定升版」。

**機制（照現有 pip-compile 慣例）**：

- 新增 `requirements-dev.in`：dev-only 工具依賴來源清單，列 `pip-audit`。標頭註明鎖檔產生指令，比照 `requirements.in`。
- 產出 `requirements-dev.txt`：以 pip-compile 產生（同 flags：`--generate-hashes --strip-extras`）。
  - 產生指令：`python -m piptools compile --generate-hashes --strip-extras --output-file=requirements-dev.txt requirements-dev.in`
- 新增 `scripts/audit.sh`（可執行）：
  ```bash
  #!/usr/bin/env bash
  # 依賴弱點掃描：掃已鎖的執行期依賴（requirements.txt）有無已知 CVE。
  # 升版前 / 定期執行。需先裝 dev 依賴：pip install -r requirements-dev.txt
  set -euo pipefail
  exec pip-audit -r requirements.txt --strict
  ```
- `CLAUDE.md`「啟動 / 開發」段補一行用法：`依賴弱點掃描（升版前/定期）：pip install -r requirements-dev.txt && bash scripts/audit.sh`。

**SDD 執行時實跑一次** `bash scripts/audit.sh`，把當下有無 CVE 的結果回報使用者（不在本任務內自動升版；升不升由使用者決定）。若環境無法 pip-compile（無網路），退而手寫最小 pinned `requirements-dev.txt` 並註明，不阻塞本項。

## 項目三：prod 上線安全檢查清單（含備份確認）

新增 `docs/ops/prod-go-live-checklist.md`，把 Phase 2 各階段延後到上線才設定的項目收斂成一份逐項清單（純文件，由使用者於部署時逐項確認勾選）。至少含：

- **Cloudflare / 藏原站**：專屬網域申請完成；原站只信 CF（`CLOUDFLARE_SHARED_SECRET` 已設，`_cloudflare_only` 生效）；真實 IP 用 `CF-Connecting-IP`。
- **傳輸安全**：`SESSION_COOKIE_SECURE=true`；`HSTS_ENABLED=true`（CF + HTTPS 就緒後）；CSP 由 Report-Only 切 enforcing（需先真機 QA：R2 縮圖跨域 img-src、inline style）。
- **地點閘**：`LOCATION_GATE_ENABLED=true` 且 super_admin 已為每店設好 `allowed_ips`（fail-closed，未設即擋該店 employee/manager）。
- **CSRF**：若 CF/Zeabur 改寫 Host 才需設 `CSRF_TRUSTED_ORIGINS=<公開網域 host>`（**填 host 勿帶 scheme**）。
- **密鑰**：`SECRET_KEY` 已設安全值（prod 用 dev 預設值會拒啟動）。
- **備份（Zeabur PostgreSQL）**：
  - Zeabur PG 自動備份是否已開啟。
  - 備份頻率 / 保留天數確認。
  - **做過至少一次還原演練**（備份能還原才算數）。
- **依賴**：上線前 `bash scripts/audit.sh` 無未處理的高風險 CVE。

## 交付

- 確認 `tests/test_dev_bypass.py`（項目一，無新碼）。
- `requirements-dev.in`、`requirements-dev.txt`、`scripts/audit.sh`、`CLAUDE.md` 補用法（項目二）。
- `docs/ops/prod-go-live-checklist.md`（項目三）。

## 不做（延後，本 spec 已記錄）

- CSP Report-Only → enforcing、HSTS 實際啟用：依賴 CF 網域 live + 真機 QA。
- 各階段累積的 Minor：見 `.superpowers/sdd/progress.md` ledger，最終整併前再統一判。
- 自動升版 / Dependabot / GitHub Actions CI：本輪採本機 script，不加 CI 基建。
