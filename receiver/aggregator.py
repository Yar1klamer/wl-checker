#!/usr/bin/env python3
"""Subscription aggregator: proxies the panel subscription and appends WL links.

Environment variables:
  WL_UPSTREAM      upstream subscription URL (default: https://127.0.0.1:45220)
  WL_FILE          path to wl_links.txt (default: /var/lib/wl-sub/wl_links.txt)
  WL_LISTEN_HOST   listen address (default: 127.0.0.1)
  WL_LISTEN_PORT   listen port (default: 45221)
"""
import base64
import http.server
import os
import re
import socketserver
import ssl
import urllib.error
import urllib.request

UPSTREAM = os.environ.get("WL_UPSTREAM", "https://127.0.0.1:45220")
WL_FILE = os.environ.get("WL_FILE", "/var/lib/wl-sub/wl_links.txt")
LISTEN_HOST = os.environ.get("WL_LISTEN_HOST", "127.0.0.1")
LISTEN_PORT = int(os.environ.get("WL_LISTEN_PORT", "45221"))

SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE

SKIP_RESP_HEADERS = {
    "transfer-encoding",
    "connection",
    "content-length",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "upgrade",
}


def read_wl_links():
    if not os.path.exists(WL_FILE):
        return []
    try:
        with open(WL_FILE, "r", encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip() and "://" in line]
    except Exception:
        return []


def merge_subscription(body_bytes):
    wl_links = read_wl_links()
    if not wl_links:
        return body_bytes

    raw_text = body_bytes.decode("utf-8", errors="ignore").strip()
    if not raw_text:
        return body_bytes

    is_plain = any(raw_text.startswith(p) for p in ("vless://", "trojan://", "vmess://", "ss://", "#"))
    if is_plain:
        lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
        merged = "\n".join(lines + wl_links) + "\n"
        return merged.encode("utf-8")

    b = re.sub(r"\s+", "", raw_text)
    b += "=" * ((4 - len(b) % 4) % 4)
    try:
        dec = base64.b64decode(b).decode("utf-8", errors="ignore").strip()
    except Exception:
        return body_bytes

    if "://" not in dec:
        return body_bytes

    lines = [l.strip() for l in dec.splitlines() if l.strip()]
    merged_plain = "\n".join(lines + wl_links)
    return base64.b64encode(merged_plain.encode("utf-8"))


class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


class SubAggregatorHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def _proxy(self):
        if self.path == "/health":
            wl = read_wl_links()
            payload = f'{{"ok":true,"wl_count":{len(wl)}}}\n'.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        target_url = UPSTREAM + self.path
        fwd_headers = {}
        for k, v in self.headers.items():
            kl = k.lower()
            if kl in ("connection", "keep-alive", "accept-encoding"):
                continue
            fwd_headers[k] = v

        body = None
        if "Content-Length" in self.headers:
            try:
                clen = int(self.headers["Content-Length"])
                if clen > 0:
                    body = self.rfile.read(clen)
            except Exception:
                pass

        req = urllib.request.Request(target_url, data=body, headers=fwd_headers, method=self.command)
        try:
            with urllib.request.urlopen(req, context=SSL_CTX, timeout=10) as resp:
                status = resp.status
                resp_headers = list(resp.headers.items())
                resp_body = resp.read()
        except urllib.error.HTTPError as e:
            status = e.code
            resp_headers = list(e.headers.items()) if e.headers else []
            resp_body = e.read()
        except Exception as e:
            err = f"upstream error: {e}\n".encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(err)))
            self.end_headers()
            self.wfile.write(err)
            return

        ct = ""
        for k, v in resp_headers:
            if k.lower() == "content-type":
                ct = v.lower()
                break

        if status == 200 and ct.startswith("text/plain") and self.command == "GET":
            resp_body = merge_subscription(resp_body)

        self.send_response(status)
        for k, v in resp_headers:
            if k.lower() in SKIP_RESP_HEADERS:
                continue
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(resp_body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(resp_body)

    def do_GET(self):
        self._proxy()

    def do_HEAD(self):
        self._proxy()

    def do_POST(self):
        self._proxy()


if __name__ == "__main__":
    srv = ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), SubAggregatorHandler)
    srv.serve_forever()
