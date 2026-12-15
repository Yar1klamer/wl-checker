"""Parsing and formatting of vless:// URIs and subscription payloads."""
from __future__ import annotations

import base64
import ipaddress
import json
import re
import urllib.parse

def decode_sub_text(raw):
    s = raw.strip()
    if "vless://" in s or "trojan://" in s or "vmess://" in s:
        return s.splitlines()
    b = re.sub(r"\s+", "", s)
    b += "=" * ((4 - len(b) % 4) % 4)
    try:
        dec = base64.b64decode(b).decode("utf-8", errors="ignore")
        if "://" in dec:
            return dec.splitlines()
    except Exception:
        pass
    return s.splitlines()

def is_bad_host(host):
    h = host.strip("[]").lower()
    if not h or h in ("localhost", "0.0.0.0", "::", "ssilkaotkl"):
        return True
    try:
        ip = ipaddress.ip_address(h)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            return True
    except ValueError:
        if "." not in h:
            return True
    return False

def strip_query_param(uri, param_name):
    base, sep, frag = uri.partition("#")
    path_part, qsep, query = base.partition("?")
    if not qsep:
        return uri
    pairs = urllib.parse.parse_qsl(query, keep_blank_values=True)
    filtered = [(k, v) for k, v in pairs if k != param_name]
    new_q = urllib.parse.urlencode(filtered, safe="/:,")
    res = f"{path_part}?{new_q}" if new_q else path_part
    return f"{res}#{frag}" if sep else res

def parse_vless(uri):
    uri = uri.strip()
    if not uri.startswith("vless://"):
        return None
    try:
        p = urllib.parse.urlparse(uri)
        uuid = urllib.parse.unquote(p.username or "")
        host = p.hostname
        port = p.port
        if not uuid or not host or not port or is_bad_host(host):
            return None
        if len(uuid) < 8 or uuid.startswith("xxxx"):
            return None
        qs = urllib.parse.parse_qs(p.query, keep_blank_values=True)
        q = {k: v[0] for k, v in qs.items()}

        enc = q.get("encryption", "none")
        if enc not in ("none", ""):
            return None
        if "pqv" in q or "mlkem" in uri.lower():
            return None

        net = q.get("type", "tcp").lower()
        if net == "raw":
            net = "tcp"
        if net not in ("tcp", "ws", "grpc", "xhttp", "httpupgrade"):
            return None

        sec = q.get("security", "none").lower()
        if sec not in ("none", "tls", "reality"):
            return None
        if sec == "reality" and not q.get("pbk"):
            return None

        clean_uri = uri
        if "allowInsecure" in q:
            clean_uri = strip_query_param(clean_uri, "allowInsecure")

        remark = urllib.parse.unquote(p.fragment or "")

        outbound = {
            "protocol": "vless",
            "settings": {
                "vnext": [{
                    "address": host,
                    "port": int(port),
                    "users": [{
                        "id": uuid,
                        "encryption": "none",
                    }],
                }]
            },
            "streamSettings": {
                "network": net,
                "security": sec,
            },
        }
        flow = q.get("flow", "")
        if flow and net == "tcp":
            outbound["settings"]["vnext"][0]["users"][0]["flow"] = flow

        if sec == "tls":
            tls_s = {}
            if q.get("sni"):
                tls_s["serverName"] = q["sni"]
            if q.get("fp"):
                tls_s["fingerprint"] = q["fp"]
            if q.get("alpn"):
                tls_s["alpn"] = [x.strip() for x in q["alpn"].split(",") if x.strip()]
            if q.get("pcs"):
                tls_s["pinnedPeerCertSha256"] = q["pcs"]
            if q.get("vcn"):
                tls_s["verifyPeerCertByName"] = q["vcn"]
            outbound["streamSettings"]["tlsSettings"] = tls_s
        elif sec == "reality":
            r_s = {
                "publicKey": q.get("pbk", ""),
                "shortId": q.get("sid", ""),
                "serverName": q.get("sni", ""),
                "fingerprint": q.get("fp", "chrome") or "chrome",
            }
            if q.get("spx"):
                r_s["spiderX"] = q["spx"]
            outbound["streamSettings"]["realitySettings"] = r_s

        if net == "ws":
            ws_s = {"path": q.get("path", "/") or "/"}
            if q.get("host"):
                ws_s["host"] = q["host"]
            outbound["streamSettings"]["wsSettings"] = ws_s
        elif net == "grpc":
            g_s = {"serviceName": q.get("serviceName", "")}
            if q.get("mode") == "multi":
                g_s["multiMode"] = True
            if q.get("authority"):
                g_s["authority"] = q["authority"]
            outbound["streamSettings"]["grpcSettings"] = g_s
        elif net == "xhttp":
            xh_s = {"path": q.get("path", "/") or "/"}
            if q.get("host"):
                xh_s["host"] = q["host"]
            if q.get("mode"):
                xh_s["mode"] = q["mode"]
            if q.get("extra"):
                try:
                    xh_s["extra"] = json.loads(q["extra"])
                except Exception:
                    pass
            outbound["streamSettings"]["xhttpSettings"] = xh_s
        elif net == "httpupgrade":
            hu_s = {"path": q.get("path", "/") or "/"}
            if q.get("host"):
                hu_s["host"] = q["host"]
            outbound["streamSettings"]["httpupgradeSettings"] = hu_s

        key = (uuid, host, int(port), net, sec, q.get("sni", ""), q.get("path", ""), q.get("serviceName", ""), q.get("pbk", ""))
        key_str = "|".join(map(str, key))
        return {
            "key": key,
            "key_str": key_str,
            "uri": clean_uri,
            "host": host,
            "port": int(port),
            "net": net,
            "sec": sec,
            "remark": remark,
            "outbound": outbound,
        }
    except Exception:
        return None
