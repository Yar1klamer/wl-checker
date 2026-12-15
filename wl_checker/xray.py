"""Xray config generation, validation and subprocess helpers."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile


def build_xray_cfg(cands, base_port):
    inbounds = []
    outbounds = []
    rules = []
    for idx, c in enumerate(cands):
        port = base_port + idx
        in_tag = f"in_{idx}"
        out_tag = f"out_{idx}"
        inbounds.append({
            "listen": "127.0.0.1",
            "port": port,
            "protocol": "socks",
            "settings": {"auth": "noauth", "udp": False},
            "tag": in_tag,
        })
        ob = json.loads(json.dumps(c["outbound"]))
        ob["tag"] = out_tag
        outbounds.append(ob)
        rules.append({
            "type": "field",
            "inboundTag": [in_tag],
            "outboundTag": out_tag,
        })
    return {
        "log": {"loglevel": "none"},
        "inbounds": inbounds,
        "outbounds": outbounds,
        "routing": {"domainStrategy": "AsIs", "rules": rules},
    }

def xray_test_cfg(cfg, xray_bin="/usr/local/bin/xray"):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
        json.dump(cfg, tf)
        path = tf.name
    try:
        p = subprocess.run([xray_bin, "run", "-test", "-c", path], capture_output=True, text=True, timeout=8)
        return p.returncode == 0
    except Exception:
        return False
    finally:
        if os.path.exists(path):
            os.unlink(path)

def filter_valid_xray_cands(cands, base_port=24000, xray_bin="/usr/local/bin/xray"):
    if not cands:
        return []
    if xray_test_cfg(build_xray_cfg(cands, base_port), xray_bin):
        return cands
    if len(cands) == 1:
        return []
    mid = len(cands) // 2
    return filter_valid_xray_cands(cands[:mid], base_port, xray_bin) + filter_valid_xray_cands(cands[mid:], base_port + mid, xray_bin)
