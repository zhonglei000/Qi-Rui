#!/usr/bin/env python3
"""ops-kb wechat egress proxy: CONNECT-only allowlist proxy on 127.0.0.1:17999.

Why: WeChat risk-controls by source IP. The jumpbox IP is hard-blocked (0/11),
while this box gets through intermittently. The KB reaches this proxy through an
SSH reverse tunnel (jumpbox 127.0.0.1:17999 -> here 127.0.0.1:17999).
"""
import select
import socket
import sys

ALLOW = {"mp.weixin.qq.com", "mmbiz.qpic.cn"}
BIND = ("127.0.0.1", 17999)


def pipe(a, b):
    try:
        while True:
            r, _, _ = select.select([a, b], [], [], 60)
            if not r:
                return
            for s in r:
                chunk = s.recv(65536)
                if not chunk:
                    return
                (b if s is a else a).sendall(chunk)
    except Exception:
        pass
    finally:
        for s in (a, b):
            try:
                s.close()
            except Exception:
                pass


def handle(conn):
    try:
        conn.settimeout(20)
        data = conn.recv(4096)
        if not data:
            conn.close()
            return
        line = data.split(b"\r\n")[0].decode("latin1")
        parts = line.split()
        if len(parts) < 2 or parts[0].upper() != "CONNECT":
            conn.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
            conn.close()
            return
        host, _, port = parts[1].partition(":")
        port = int(port or 443)
        if host not in ALLOW:
            conn.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            conn.close()
            return
        upstream = socket.create_connection((host, port), timeout=20)
        conn.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        pipe(conn, upstream)
    except Exception:
        try:
            conn.close()
        except Exception:
            pass


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(BIND)
    srv.listen(64)
    sys.stderr.write("wechat-proxy listening on %s:%d (allow %s)\n" % (BIND[0], BIND[1], ",".join(sorted(ALLOW))))
    sys.stderr.flush()
    while True:
        conn, _ = srv.accept()
        import threading

        threading.Thread(target=handle, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    main()
