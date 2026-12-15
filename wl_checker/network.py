"""Raw TCP and SOCKS5 curl probes."""
from __future__ import annotations

import socket
import subprocess
import time

def tcp_check(cand, timeout=1.3):
    try:
        t0 = time.monotonic()
        with socket.create_connection((cand["host"], cand["port"]), timeout=timeout):
            cand["tcp_ms"] = int((time.monotonic() - t0) * 1000)
            return True
    except Exception:
        return False

def curl_probe(port, url, timeout=6, with_body=False, head_only=False):
    cmd = [
        "curl", "-sS",
        "--socks5-hostname", f"127.0.0.1:{port}",
        "--max-time", str(timeout),
    ]
    if head_only:
        cmd += ["-I"]
    if not with_body:
        cmd += ["-o", "/dev/null", "-w", "%{http_code} %{size_download} %{time_total} %{time_starttransfer}", url]
    else:
        cmd += [url]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 2)
        if p.returncode != 0:
            return None
        if with_body:
            return p.stdout.strip()
        parts = p.stdout.strip().split()
        if len(parts) < 3:
            return None
        ttfb = float(parts[3]) if len(parts) >= 4 else 0.0
        return int(parts[0]), int(parts[1]), float(parts[2]), ttfb
    except Exception:
        return None
