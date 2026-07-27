# P2-e Phase 2 收尾 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 收尾 Phase 2 —— 加依賴弱點掃描機制（pip-audit）並實跑一次、把各階段延後的 prod 上線設定收斂成一份檢查清單；`/dev` 後門 prod 關閉已由既有測試涵蓋，僅確認。

**Architecture:** 依賴掃描照現有 lock 慣例（`requirements-dev.in`→hashed `requirements-dev.txt`）+ `scripts/audit.sh`；因本專案 venv 由 **uv** 管理（venv 內無 pip），鎖檔與掃描皆走 `uv`。上線檢查清單為純文件。

**Tech Stack:** uv（0.11.31，`/home/hirain0126/.local/bin/uv`）、pip-audit、bash、Markdown。

**Spec:** `docs/superpowers/specs/2026-07-27-phase2-p2e-wrapup-design.md`

## Global Constraints

- 分支 `feat/phase2-security`，續疊、不 merge。
- 回覆與 commit 訊息用繁體中文。
- **環境**：`.venv` 由 uv 建立，**venv 內無 pip**；用 `uv`（已在 PATH）操作依賴。網路可連 PyPI。
- **不加 CI 基建**（無 GitHub Actions / Dependabot）；本輪採本機 script。
- 依賴 lock 照現有慣例：`.in` 為來源、compile 產 hashed `.txt`。
- 後端測試指令 `.venv/bin/python -m pytest`。
- 不做 CSP enforcing / HSTS 啟用（依賴 CF 網域，spec 已延後）；不自動升版（掃描結果交使用者決定）。

## Pre-flight（項目一：`/dev` prod 關閉 —— 僅確認，無新碼、無 commit）

執行前先確認既有安全不變式測試綠：

Run: `.venv/bin/python -m pytest tests/test_dev_bypass.py -q`
Expected: PASS（3 tests：預設不註冊、prod 開旗標也不註冊、dev 開旗標才註冊）。

確認綠即代表項目一達標，不新增程式碼。若非綠才需另議（本 plan 未預期）。

---

### Task 1: 依賴弱點掃描（pip-audit）

**Files:**
- Create: `requirements-dev.in`
- Create: `requirements-dev.txt`（由 uv compile 產生）
- Create: `scripts/audit.sh`（可執行）
- Modify: `CLAUDE.md`（「啟動 / 開發」段補一行用法）

**Interfaces:**
- Produces: `scripts/audit.sh` —— 可執行、掃 `requirements.txt` 的已知 CVE；退出碼非 0 代表有發現或蒐集失敗（`--strict`）。

- [ ] **Step 1: 建 `requirements-dev.in`**

新建 `requirements-dev.in`：

```
# expense-report 開發/維運工具依賴（來源清單；非執行期依賴，不進 image）。
# 鎖檔產生（本專案 uv-managed）：
#   uv pip compile --generate-hashes --output-file=requirements-dev.txt requirements-dev.in
# 用途：依賴弱點掃描（scripts/audit.sh）。
# 不釘版：由 compile 鎖到當下最新版，精確版本+hash 記在 requirements-dev.txt。
pip-audit
```

- [ ] **Step 2: 產生 hashed `requirements-dev.txt`**

Run: `uv pip compile --generate-hashes --output-file=requirements-dev.txt requirements-dev.in`
Expected: 產生含 `--hash=sha256:...` 的 `requirements-dev.txt`（pip-audit + 其 transitive deps）。

若無法連網 / uv compile 失敗：退而手寫 `requirements-dev.txt` 僅列 `pip-audit`（不帶 hash），並在檔頂註明「未 compile：環境限制，暫無 hash」。以 DONE_WITH_CONCERNS 回報此退路。

- [ ] **Step 3: 建 `scripts/audit.sh`**

新建 `scripts/audit.sh`：

```bash
#!/usr/bin/env bash
set -euo pipefail
# 依賴弱點掃描：掃 requirements.txt 已鎖版本的已知 CVE。升版前 / 定期執行。
# 本專案 venv 由 uv 管理（venv 內無 pip）；優先用 uv 跑釘版 pip-audit（不污染 venv、不需先安裝）。
# 一般 pip 環境可改：pip install -r requirements-dev.txt && pip-audit -r requirements.txt --strict
cd "$(dirname "$0")/.."
if command -v uv >/dev/null 2>&1; then
  exec uv run --no-project --with-requirements requirements-dev.txt -- \
    pip-audit -r requirements.txt --strict
fi
exec pip-audit -r requirements.txt --strict
```

- [ ] **Step 4: 設可執行**

Run: `chmod +x scripts/audit.sh`

- [ ] **Step 5: 補 CLAUDE.md 用法**

在 `CLAUDE.md`「## 啟動 / 開發」段的測試那行之後，加一行：

```markdown
- 依賴弱點掃描（升版前/定期）：`bash scripts/audit.sh`（用 uv 跑釘版 pip-audit 掃 requirements.txt 的已知 CVE）
```

- [ ] **Step 6: 實跑一次，回報 CVE 結果**

Run: `bash scripts/audit.sh`
Expected: pip-audit 執行完成並列出 requirements.txt 有無已知 CVE。

**把完整輸出（有無 CVE、哪些套件/建議版本）記進報告檔**，交使用者決定升不升版。**本任務不自動升版**。注意 `--strict` 下若有 CVE 或蒐集失敗會回非 0 退出碼——這是預期行為，據實回報，不要為了讓指令回 0 而改動 requirements。

- [ ] **Step 7: Commit**

```bash
git add requirements-dev.in requirements-dev.txt scripts/audit.sh CLAUDE.md
git commit -m "chore(security): P2-e 依賴弱點掃描（pip-audit + scripts/audit.sh，走 uv）"
```

---

### Task 2: prod 上線安全檢查清單

**Files:**
- Create: `docs/ops/prod-go-live-checklist.md`

**Interfaces:**
- Produces: 一份逐項 Markdown 清單，收斂 Phase 2 所有「上線才設定」的旗標 + 備份確認。

- [ ] **Step 1: 建 `docs/ops/prod-go-live-checklist.md`**

新建 `docs/ops/prod-go-live-checklist.md`（內容完整，勿留 TBD）：

```markdown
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
- [ ] Zeabur PostgreSQL 自動備份已開啟。
- [ ] 確認備份頻率 / 保留天數符合需求。
- [ ] **已做過至少一次還原演練**（備份能還原才算數）。

## 依賴
- [ ] 上線前 `bash scripts/audit.sh` 無未處理的高風險 CVE（有 CVE 則評估升版或接受風險）。
```

- [ ] **Step 2: Commit**

```bash
git add docs/ops/prod-go-live-checklist.md
git commit -m "docs(ops): P2-e prod 上線安全檢查清單（收斂各階段旗標 + 備份確認）"
```

---

## Self-Review

**Spec coverage：**
- 項目一 `/dev` prod 關閉確認 → Pre-flight（跑 test_dev_bypass.py，無新碼）✅
- 項目二 依賴掃描：`requirements-dev.in`/`.txt`、`scripts/audit.sh`、CLAUDE.md 用法、實跑一次回報 → Task 1 Step1–7 ✅
- 項目三 prod 上線檢查清單（含備份 + 各延後旗標）→ Task 2 ✅
- 不做 CSP/HSTS enforcing、不自動升版、不加 CI → Global Constraints + Task 1 Step6 註記 ✅

**Placeholder scan：** checklist 內容完整、無 TBD；所有步驟含實際檔案內容與指令。

**Type/一致性：** `scripts/audit.sh` 於 Task1 建立、被 CLAUDE.md（Step5）與 checklist「依賴」節（Task2）引用，路徑一致；`requirements-dev.txt` 由 Step2 產生、被 audit.sh（Step3）以 `--with-requirements` 引用，一致。

**環境正確性：** 已探測確認 venv 由 uv 管理、無 pip、uv 在 PATH、網路可連 PyPI —— 故所有依賴操作走 `uv`，Step2/Step6 可在此環境實跑。
