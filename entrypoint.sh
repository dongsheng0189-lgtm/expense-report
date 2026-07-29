#!/bin/sh
# 容器啟動：先套用 DB migration（idempotent，已在 head 則 no-op），再起 gunicorn。
# 單一 instance 部署最單純；若未來跑多 replica，改為手動一次性 migrate（見 docs/ops/zeabur-deploy-guide.md）。
set -e

echo "[entrypoint] running database migrations (flask db upgrade)…"
flask db upgrade

echo "[entrypoint] seeding defaults (categories + doc_types，idempotent)…"
flask seed

echo "[entrypoint] starting gunicorn…"
exec gunicorn -c gunicorn.conf.py wsgi:app
