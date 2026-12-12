#!/usr/bin/env python3
"""Low-token connectivity check for the configured OpenAI-compatible model."""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from ai import client  # noqa: E402


def main():
    if not client.enabled():
        print("AI not configured: set /etc/kb/ai.token or KB_AI_KEY")
        return 2
    started = time.monotonic()
    try:
        result = client.chat(
            [{"role": "user", "content": "Reply with exactly OK."}],
            max_tokens=8,
            temperature=0,
        )
    except Exception as exc:
        status = getattr(exc, "status", 0)
        print("AI request failed: type=%s http_status=%s" % (type(exc).__name__, status))
        return 1
    elapsed = round(time.monotonic() - started, 2)
    usage = result.get("usage") or {}
    reply = " ".join(str(result.get("content") or "").split())[:32]
    print("AI request ok: model=%s elapsed_seconds=%s total_tokens=%s reply=%r"
          % (client.model_name(), elapsed, usage.get("total_tokens", "unknown"), reply))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
