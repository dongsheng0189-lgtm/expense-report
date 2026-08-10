#!/bin/sh
# 容器啟動：先套用 DB migration（idempotent，已在 head 則 no-op），再起 gunicorn。
# 單一 instance 部署最單純；若未來跑多 replica，改為手動一次性 migrate（見 docs/ops/zeabur-deploy-guide.md）。
set -e

# 每個階段都印 UTC 時間戳：冷啟動時使用者等的就是這段，沒有時間戳就無法知道
# 「卡住的 5 秒」是花在 migrate、seed，還是 gunicorn 載入 dlib / face 模型。
stamp() { echo "[entrypoint $(date -u +%H:%M:%S)] $*"; }

stamp "boot start — running database migrations (flask db upgrade)…"
flask db upgrade

stamp "migrations done — seeding defaults (categories + doc_types，idempotent)…"
flask seed

stamp "seed done — starting gunicorn（此後由 gunicorn 自己的 log 接手，worker 啟動會再印一次）…"
exec gunicorn -c gunicorn.conf.py wsgi:app
