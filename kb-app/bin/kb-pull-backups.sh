#!/usr/bin/env bash
# kb-pull-backups.sh — 从跳板机拉取加密备份（异地副本）
# 只拉 *.enc；本地保留最近 KEEP 份（按 mtime）
set -euo pipefail

SRC="${KB_PULL_SRC:-kb-host:/var/backups/kb/}"
DEST="${KB_PULL_DEST:-/root/date/kb-backups}"
KEEP="${KB_PULL_KEEP:-14}"

mkdir -p "$DEST"
chmod 700 "$DEST"

rsync -az \
  --include='*/' \
  --include='*.enc' \
  --exclude='*' \
  "$SRC" "$DEST/"

# 保留最近 KEEP 份（只处理 kb-*.enc）
ls -1t "$DEST"/kb-*.enc 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -f

COUNT=$(ls -1 "$DEST"/kb-*.enc 2>/dev/null | wc -l)
NEWEST=$(ls -1t "$DEST"/kb-*.enc 2>/dev/null | head -1)
SUM=$(sha256sum "$NEWEST" | awk '{print $1}')
echo "pulled ok: $COUNT enc kept; newest=$(basename "$NEWEST") sha256=$SUM"
