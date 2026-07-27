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
