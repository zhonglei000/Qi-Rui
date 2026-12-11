"""Run from kb-app after installing Playwright and its Chromium browser.

    npm install --no-save --prefix /tmp/qi-browser playwright
    /tmp/qi-browser/node_modules/.bin/playwright install chromium
    NODE_PATH=/tmp/qi-browser/node_modules python tests/browser/run.py
"""

import os
from pathlib import Path
import subprocess
import sys
from threading import Event
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from test_auth_methods import AuthMethodsCase
from server import api, main as server_main, store


def seed(case):
    revision = api.get_entry(case.vault, case.entry_id)[1]["revision"]
    status, result = api.verify_entry(case.vault, case.entry_id, {
        "revision": revision, "env": "lab", "version": "1.0",
    })
    assert status == 200, result
    status, result = api.update_entry(case.vault, case.entry_id, {
        "meta": {"env": "生产 / 华东集群", "version": "Kubernetes 1.33 / containerd 2.0 / Ubuntu 24.04 / build 2026-12"},
    })
    assert status == 200, result

    for i in range(51):
        entry_id = "pager-%02d" % i
        store.write_entry(case.vault, entry_id, {
            "id": entry_id, "type": "scratch", "title": "分页笔记 %02d" % i,
            "date": "2026-12-09", "status": "draft", "pinned": True,
            "systems": ["Kubernetes"], "folder": "Target" if i == 0 else "",
        }, "分页测试正文")
    for i in range(201):
        entry_id = "pending-%03d" % i
        store.write_entry(case.vault, entry_id, {
            "id": entry_id, "type": "runbook", "title": "待复核 %03d" % i,
            "date": "2026-12-08", "status": "verified", "systems": ["lab"],
        }, "待复核测试正文")


def main():
    case = AuthMethodsCase()
    build_server = server_main.build_server
    with patch.object(server_main, "build_server",
                      side_effect=lambda host, port, vault: build_server(host, port, vault, max_workers=16)):
        case.setUp()
    release_body = Event()
    serve_get = server_main.Handler.do_GET

    def serve_slow_list(handler):
        url = urlsplit(handler.path)
        if url.path != "/api/entries" or parse_qs(url.query).get("type") != ["guide"]:
            return serve_get(handler)
        handler.send_response(200)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", "14")
        handler.end_headers()
        handler.wfile.write(b'{"entries":')
        handler.wfile.flush()
        release_body.wait(30)
        handler.close_connection = True

    try:
        seed(case)
        env = dict(os.environ, QI_TEST_ORIGIN=f"http://127.0.0.1:{case.port}",
                   QI_TEST_COOKIE=case.login_cookie(), QI_TEST_ENTRY=case.entry_id)
        with patch.object(server_main.Handler, "do_GET", serve_slow_list):
            subprocess.run(["node", str(HERE / "workspace.cjs")], env=env, check=True, timeout=90)
    finally:
        release_body.set()
        case.tearDown()


if __name__ == "__main__":
    main()
