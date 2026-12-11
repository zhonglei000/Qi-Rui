"""AI 层（契约 §4.6）：状态 / 摘要 / 问答。产物只写 _derived/，绝不回写条目。"""

from . import ask, client, redact, session, summarize


def status(root):
    used = client.budget_used_today(root)
    return 200, {
        "enabled": client.enabled(),
        "model": client.model_name(),
        "base": client.base_url(),
        "key_present": bool(client.api_key()),
        "budget_used_today": used,
        "budget_limit": client.budget_limit(),
    }


def summarize_entry(root, payload):
    return summarize.handle(root, payload)


def ask_question(root, payload):
    return ask.handle(root, payload)


__all__ = ["status", "summarize_entry", "ask_question", "client", "redact", "session"]
