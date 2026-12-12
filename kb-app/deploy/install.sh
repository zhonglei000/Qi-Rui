#!/usr/bin/env bash
# Build a versioned release archive locally and deploy it with automatic rollback.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
HOST=${1:-}
if [[ -z "$HOST" ]]; then
  echo "usage: bash kb-app/deploy/install.sh SSH_HOST" >&2
  exit 2
fi
VERSION=$(tr -d '[:space:]' < "$ROOT/VERSION")
if [[ ! "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+([.-][A-Za-z0-9.-]+)?$ ]]; then
  echo "invalid VERSION: $VERSION" >&2
  exit 2
fi
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
ARCHIVE="$TMP/qi-rui-${VERSION}.tar.gz"
tar -C "$ROOT" -czf "$ARCHIVE" \
  VERSION server parse static ai ingest wechat search bin \
  deploy/kb.service deploy/kb-backup.service deploy/kb-backup.timer deploy/healthcheck.py
scp -q "$ARCHIVE" "$HOST:/tmp/qi-rui-${VERSION}.tar.gz"
scp -q "$ROOT/deploy/kb-deploy-remote.sh" "$HOST:/tmp/kb-deploy-remote.sh"
ssh "$HOST" "sudo bash /tmp/kb-deploy-remote.sh '$VERSION' '/tmp/qi-rui-${VERSION}.tar.gz'"
