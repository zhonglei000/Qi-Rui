#!/usr/bin/env bash
# 从任意工作目录执行：bash /path/to/kb-app/deploy/install.sh [host]
set -euo pipefail
HOST=${1:-kb-host}
DEST=/opt/kb/app
cd "$(dirname "$0")/.."

echo "== sync code =="
ssh "$HOST" 'mkdir -p /opt/kb/app'
rsync -az --relative --delay-updates --delete-delay \
  --exclude '__pycache__' --exclude '*.pyc' \
  ./server/ ./parse/ ./static/ ./search/ ./ai/ ./ingest/ ./wechat/ "$HOST:$DEST/"

echo "== verify release =="
ssh "$HOST" "cd '$DEST' && PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -c 'from server import main; from search import query; from ai import ask; from ingest import docs; from wechat import extract' && test -s static/vendor/markdown-editor.js"

echo "== systemd =="
scp -q deploy/kb.service "$HOST:/etc/systemd/system/kb.service"
ssh "$HOST" 'systemctl daemon-reload && systemctl enable kb.service && systemctl restart kb.service'

echo "== health =="
ssh "$HOST" 'curl -fsS --retry 5 --retry-connrefused --max-time 3 http://127.0.0.1:8481/login -o /dev/null && systemctl is-active kb.service'

echo "== nginx =="
scp -q deploy/kb-nginx.conf "$HOST:/etc/nginx/conf.d/kb.conf"
ssh "$HOST" 'nginx -t && systemctl reload nginx'
