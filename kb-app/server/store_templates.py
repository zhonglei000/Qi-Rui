"""模板（契约 §4.12）：内置模板、列表与读取。"""

import os
import re
import time

from . import store  # 循环 import：store 的属性只在调用时读取

# ------------------------------------------------------ 模板（§4.12）

TEMPLATE_NAME_RE = re.compile(r"^[a-z0-9-]+$")
BUILTIN_TEMPLATES = {
    "incident": {
        "type": "incident",
        "title": "事故模板",
        "tags": [],
        "body": (
            "## 现象\n\n（用户可感知的表现、起止时间、影响面）\n\n"
            "## 影响\n\n（影响的服务/用户/资损，量化）\n\n"
            "## 证据链\n\n- [seq 1] 关键命令与输出 —— 证明了什么\n\n"
            "## 根因\n\n（一句话根因 + 支撑证据）\n\n"
            "## 处置\n\n1. 临时止血\n2. 根本修复\n\n"
            "## 待办\n\n- [ ] 跟进项（负责人 / 期限）\n"
        ),
    },
    "runbook": {
        "type": "runbook",
        "title": "运维手册模板",
        "tags": [],
        "body": (
            "## 适用场景\n\n（什么情况下用这份手册）\n\n"
            "## 前置检查\n\n- [ ] 权限 / 依赖 / 备份是否就绪\n\n"
            "## 步骤\n\n1. 第一步\n2. 第二步\n\n"
            "## 验证\n\n（怎么确认做对了）\n\n"
            "## 回滚\n\n（出问题怎么退回去）\n"
        ),
    },
    "command": {
        "type": "command",
        "title": "命令模板",
        "tags": [],
        "body": (
            "## 命令本体\n\n```bash\n（只读登录到目标机执行的一条命令）\n```\n\n"
            "## 参数解释\n\n- `-x`：（这个参数做什么）\n\n"
            "## 使用场景\n\n（什么时候该用它，什么时候不该用）\n\n"
            "## 预期输出\n\n（正常输出长什么样，关键字段怎么读）\n\n"
            "## 常见错误\n\n- `报错原文`：（原因 / 处理）\n\n"
            "## 注意事项\n\n（权限、影响面、是否只读、生产环境限制）\n"
        ),
    },
    "system": {
        "type": "system",
        "title": "组件模板",
        "tags": [],
        "body": (
            "## 定位\n\n（这个组件在架构里负责什么，上下游是谁）\n\n"
            "## 依赖\n\n（依赖的中间件 / 配置 / 端口 / 证书）\n\n"
            "## 常见故障模式\n\n- （症状 → 原因 → 处置）\n\n"
            "## 监控指标\n\n（看哪些指标判断健康，阈值多少）\n\n"
            "## 关联 Runbook\n\n- （链接到对应的 runbook 条目）\n"
        ),
    },
}


def templates_dir(root):
    return os.path.join(root, store.TEMPLATES_DIR)


def valid_template_name(name):
    return bool(TEMPLATE_NAME_RE.match(name or ""))


def ensure_templates(root):
    """首次使用（目录不存在）时写入内置模板；已存在的文件绝不覆盖。"""
    directory = templates_dir(root)
    if not os.path.isdir(directory):
        os.makedirs(directory, exist_ok=True)
    for name, spec in BUILTIN_TEMPLATES.items():
        path = os.path.join(directory, name + ".md")
        if os.path.exists(path):
            continue
        today = time.strftime("%Y-%m-%d")
        meta = {"id": name, "type": spec["type"], "title": spec["title"],
                "date": today, "updated": today,
                "systems": [], "tags": list(spec["tags"]), "related": []}
        store.atomic_write(path, store.render_document(meta, spec["body"]))
    return directory


def list_templates(root):
    ensure_templates(root)
    items = []
    directory = templates_dir(root)
    try:
        names = sorted(name for name in os.listdir(directory)
                       if name.endswith(".md") and not name.startswith("."))
    except OSError:
        return items
    for name in names:
        path = os.path.join(directory, name)
        title, body = name[:-3], ""
        try:
            meta, body = store.read_entry(path)
            title = str(meta.get("title") or title)
        except (store.StoreError, UnicodeDecodeError, OSError):
            pass
        items.append({"name": name[:-3], "title": title, "body": body or ""})
    return items


def read_template(root, name):
    ensure_templates(root)
    if not valid_template_name(name):
        return None
    path = os.path.join(templates_dir(root), name + ".md")
    if not os.path.isfile(path):
        return None
    return store.read_entry(path)


