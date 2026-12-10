#!/usr/bin/env bash
# 从开发机执行：bash deploy/install.sh
set -euo pipefail
HOST=${1:-kb-host}
DEST=/opt/kb/app

echo "== sync code =="
ssh "$HOST" 'mkdir -p /opt/kb/app'
rsync -az --delete --exclude '__pycache__' --exclude '*.pyc' \
  server/ parse/ static/ "$HOST:$DEST/"

echo "== systemd =="
scp -q deploy/kb.service "$HOST:/etc/systemd/system/kb.service"
ssh "$HOST" 'systemctl daemon-reload && systemctl enable --now kb.service && sleep 1 && systemctl is-active kb.service'

echo "== nginx =="
scp -q deploy/kb-nginx.conf "$HOST:/etc/nginx/conf.d/kb.conf"
ssh "$HOST" 'nginx -t && systemctl reload nginx'

echo "== health =="
ssh "$HOST" 'curl -s --max-time 3 http://127.0.0.1:8481/api/health; echo; systemctl show kb -p MemoryCurrent'
