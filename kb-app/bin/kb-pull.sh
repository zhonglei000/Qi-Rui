#!/usr/bin/env bash
set -euo pipefail
rsync -a --delete kb-host:/var/backups/kb/ /root/date/kb-backups/
ls -1t /root/date/kb-backups/kb-*.tar.gz 2>/dev/null | tail -n +8 | xargs -r rm -f
