#!/usr/bin/env python3
"""Authenticated local health probe. Never prints or stores the session cookie."""
import argparse
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request
import os
import sys

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)
from server import security


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8481")
    parser.add_argument("--version", default="")
    args = parser.parse_args()

    stamp = str(int(time.time()))
    signature = hmac.new(security.session_secret(), stamp.encode("ascii"), hashlib.sha256).hexdigest()
    request = urllib.request.Request(
        args.url.rstrip("/") + "/api/health",
        headers={"Cookie": "kb_session=%s.%s" % (stamp, signature)},
    )
    try:
        with urllib.request.urlopen(request, timeout=4) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError) as exc:
        print("healthcheck failed: %s" % exc)
        return 1
    if not payload.get("ok"):
        print("healthcheck failed: response did not report ok")
        return 1
    if args.version and payload.get("version") != args.version:
        print("healthcheck failed: expected version %s, got %s"
              % (args.version, payload.get("version", "unknown")))
        return 1
    print("healthcheck ok: version=%s entries=%s rss_mb=%s"
          % (payload.get("version"), payload.get("count"), payload.get("rss_mb")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
