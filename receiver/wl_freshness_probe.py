#!/usr/bin/env python3
"""Verify the current WL list through the regular HTTPS subscription endpoint.

Environment variables:
  WL_PROBE_HOST  panel domain to query (required, e.g. panel.example.com)
  WL_PROBE_PORT  HTTPS port (default: 443)
  WL_XUI_DB      path to 3x-ui SQLite DB (default: /etc/x-ui/x-ui.db)
  WL_STATE_DIR   state directory (default: /var/lib/wl-sub)
"""

import base64
from collections import Counter
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time
import urllib.parse


HOST = os.environ.get("WL_PROBE_HOST", "")
PORT = int(os.environ.get("WL_PROBE_PORT", "443"))
DB = os.environ.get("WL_XUI_DB", "/etc/x-ui/x-ui.db")
STATE = Path(os.environ.get("WL_STATE_DIR", "/var/lib/wl-sub"))
LINKS = STATE / "wl_links.txt"
RESULT = STATE / "wl_freshness.json"
REMOTE_STATUS = STATE / "wl_remote_status.json"
MAX_RESPONSE = 256 * 1024
STALE_SECONDS = 45 * 60


class ProbeError(Exception):
    pass


def read_status(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def write_status(path, status):
    out = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    tmp = Path(out.name)
    try:
        with out:
            json.dump(status, out, ensure_ascii=False, indent=2)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def utc(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def current_snapshot():
    with LINKS.open(encoding="utf-8") as f:
        content = f.read(MAX_RESPONSE + 1)
        version = os.fstat(f.fileno())
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    if not lines or len(content) > MAX_RESPONSE or not all(line.startswith("vless://") for line in lines):
        raise ProbeError("invalid_published_list")
    return lines, version


def subscription_path(now):
    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=2) as db:
        row = db.execute("SELECT value FROM settings WHERE key = 'subPath'").fetchone()
        if not row or not re.fullmatch(r"/[A-Za-z0-9_/-]+/?", row[0]):
            raise ProbeError("invalid_subscription_path")
        base = row[0].rstrip("/")
        eligible = {}
        for protocol, raw, stream in db.execute(
            "SELECT protocol, settings, stream_settings FROM inbounds WHERE enable = 1"
        ):
            transport = json.loads(stream).get("network")
            if transport == "splithttp":
                transport = "xhttp"
            if (protocol, transport) not in EXPECTED_TRANSPORTS:
                continue
            for client in json.loads(raw).get("clients", []):
                sid = client.get("subId", "")
                expires = client.get("expiryTime", 0)
                if client.get("enable", True) and (expires <= 0 or expires > now * 1000):
                    if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", sid):
                        eligible.setdefault(sid, set()).add((protocol, transport))
    shared = [sid for sid, transports in eligible.items() if EXPECTED_TRANSPORTS <= transports]
    if not shared:
        raise ProbeError("no_active_probe_subscription")
    return base + "/" + min(shared)


EXPECTED_TRANSPORTS = {("vless", "ws"), ("vless", "xhttp"), ("trojan", "grpc")}


def read_subscription(path):
    if not HOST:
        raise ProbeError("probe_host_not_configured")
    conn = http.client.HTTPSConnection(HOST, PORT, timeout=8)
    try:
        conn.request("GET", path, headers={
            "User-Agent": "v2rayN",
            "Accept": "text/plain",
            "Accept-Encoding": "identity",
            "Cache-Control": "no-cache",
            "X-WL-Freshness-Probe": "local-v1",
        })
        response = conn.getresponse()
        if response.status != 200:
            raise ProbeError(f"http_{response.status}")
        return response.read(MAX_RESPONSE + 1)
    finally:
        conn.close()


def decode_lines(body):
    if not body or len(body) > MAX_RESPONSE:
        raise ProbeError("invalid_body_size")
    text = body.decode("utf-8").strip()
    if "://" not in text:
        compact = "".join(text.split())
        text = base64.b64decode(compact + "=" * (-len(compact) % 4), validate=True).decode("utf-8")
    return [line.strip() for line in text.splitlines() if "://" in line]


def verify_delivery(lines, expected):
    received = Counter(lines)
    wanted = Counter(expected)
    if wanted - received:
        raise ProbeError("published_profiles_missing")
    base = list((received - wanted).elements())
    transports = set()
    for line in base:
        url = urllib.parse.urlsplit(line)
        params = urllib.parse.parse_qs(url.query)
        transport = params.get("type", [""])[0].lower()
        transports.add((url.scheme.lower(), {"splithttp": "xhttp"}.get(transport, transport)))
    if not EXPECTED_TRANSPORTS <= transports:
        raise ProbeError("base_profiles_missing")
    return len(base)


def check(status):
    for _ in range(2):
        expected, before = current_snapshot()
        now = time.time()
        status["publication"] = {
            "published_at_utc": utc(before.st_mtime),
            "age_seconds": max(0, round(now - before.st_mtime)),
            "published_count": len(expected),
            "result": "stale" if now - before.st_mtime >= STALE_SECONDS else "ok",
        }
        served = decode_lines(read_subscription(subscription_path(now)))
        _, after = current_snapshot()
        if (before.st_ino, before.st_mtime_ns) != (after.st_ino, after.st_mtime_ns):
            continue
        base_count = verify_delivery(served, expected)
        return {"wl_count": len(expected), "base_count": base_count}
    raise ProbeError("publication_changed_during_check")


def main():
    last = read_status(RESULT)
    home = read_status(REMOTE_STATUS).get("status")
    marker = home.get("checker_freshness") if isinstance(home, dict) else None
    status = {
        "home_last_seen": marker if isinstance(marker, dict) else None,
        "publication": {"result": "unavailable"},
        "client": {
            "result": "error",
            "last_success_at_utc": last.get("client", {}).get("last_success_at_utc"),
        },
    }
    try:
        result = check(status)
        status["client"].update(result, result="ok", last_success_at_utc=utc(time.time()))
    except ProbeError as exc:
        status["client"]["reason"] = str(exc)
    except (OSError, ValueError, sqlite3.Error, http.client.HTTPException, TypeError) as exc:
        status["client"]["reason"] = type(exc).__name__
    status["client"]["checked_at_utc"] = utc(time.time())
    write_status(RESULT, status)
    print(json.dumps({
        "publication": status["publication"],
        "client": status["client"],
    }), flush=True)
    if status["publication"]["result"] == "stale":
        print("WARNING: WL publication is at least 45 minutes old", file=sys.stderr)
    return int(status["client"]["result"] != "ok" or status["publication"]["result"] != "ok")


if __name__ == "__main__":
    sys.exit(main())
