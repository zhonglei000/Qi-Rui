#!/usr/bin/env bash
# Runs on the target host as root. The active code is switched by symlink.
set -euo pipefail
VERSION=${1:?release version required}
ARCHIVE=${2:?archive path required}
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+([.-][A-Za-z0-9.-]+)?$ ]] || { echo "invalid version" >&2; exit 2; }
[[ -f "$ARCHIVE" ]] || { echo "release archive missing: $ARCHIVE" >&2; exit 2; }
[[ $(id -u) -eq 0 ]] || { echo "run as root" >&2; exit 2; }

BASE=/opt/kb
RELEASES="$BASE/releases"
APP="$BASE/app"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
RELEASE="$RELEASES/${VERSION}-${STAMP}"
mkdir -p "$RELEASES" /etc/kb /var/lib/kb /srv/kb-vault /var/backups/kb
chmod 700 /var/backups/kb
mkdir "$RELEASE"
tar -xzf "$ARCHIVE" -C "$RELEASE" --no-same-owner

if ! python3 "$RELEASE/server/main.py" --check-config; then
  echo "release preflight failed; active version was not changed" >&2
  rm -rf "$RELEASE"
  exit 1
fi

OLD_TARGET=""
if [[ -L "$APP" ]]; then
  OLD_TARGET=$(readlink -f "$APP")
elif [[ -d "$APP" ]]; then
  OLD_TARGET="$RELEASES/legacy-${STAMP}"
  cp -a "$APP" "$OLD_TARGET"
fi
UNIT=/etc/systemd/system/kb.service
OLD_UNIT="$RELEASES/kb.service.before-${STAMP}"
if [[ -f "$UNIT" ]]; then cp -a "$UNIT" "$OLD_UNIT"; fi

install -m 0644 "$RELEASE/deploy/kb.service" "$UNIT"
systemctl daemon-reload
systemctl enable kb.service
rm -f "$BASE/app.next"
ln -s "$RELEASE" "$BASE/app.next"
mv -Tf "$BASE/app.next" "$APP"

rollback_release() {
  echo "new release failed; restoring previous release" >&2
  if [[ -n "$OLD_TARGET" && -d "$OLD_TARGET" ]]; then
    ln -s "$OLD_TARGET" "$BASE/app.rollback"
    mv -Tf "$BASE/app.rollback" "$APP"
  else
    rm -f "$APP"
  fi
  if [[ -f "$OLD_UNIT" ]]; then
    install -m 0644 "$OLD_UNIT" "$UNIT"
  else
    rm -f "$UNIT"
    systemctl disable kb.service || true
  fi
  systemctl daemon-reload
  systemctl restart kb.service || true
}

if ! systemctl restart kb.service; then
  rollback_release
  exit 1
fi

HEALTH_OK=0
for attempt in $(seq 1 20); do
  if python3 "$APP/deploy/healthcheck.py" --version "$VERSION"; then
    HEALTH_OK=1
    break
  fi
  sleep 1
done

if [[ "$HEALTH_OK" -ne 1 ]]; then
  rollback_release
  exit 1
fi

find "$RELEASES" -mindepth 1 -maxdepth 1 -type d -name '[0-9]*' -printf '%T@ %p\n' \
  | sort -nr | awk 'NR > 3 {sub(/^[^ ]+ /, ""); print}' \
  | while IFS= read -r old; do
      [[ "$old" == "$RELEASE" || "$old" == "$OLD_TARGET" ]] || rm -rf -- "$old"
    done
rm -f "$OLD_UNIT" "$ARCHIVE" /tmp/kb-deploy-remote.sh
echo "deployed Qi-Rui $VERSION at $RELEASE"
