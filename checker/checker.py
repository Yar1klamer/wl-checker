#!/usr/bin/env python3
"""WL checker: selects VLESS servers from public white-list subscriptions.

Fetches candidate subscription lists, probes TCP reachability, HTTP 204,
speed and stability through xray, ranks the alive candidates and writes
wl_links.txt / wl_status.json together with the ranking state.

Environment variables:
  WL_STATE_DIR    state directory (default: /var/lib/wl-sub)
  WL_XRAY_BIN     path to xray binary (default: /usr/local/bin/xray)
  WL_SOURCE_HOST  checker name written to status files (default: home-checker)
"""
import base64
import concurrent.futures
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

from wl_ranking import read_json, rank_candidates, selection_status, update_history, write_json

STATE_DIR = os.environ.get("WL_STATE_DIR", "/var/lib/wl-sub")
OUT_TXT = os.path.join(STATE_DIR, "wl_links.txt")
OUT_JSON = os.path.join(STATE_DIR, "wl_status.json")
SUBS_CACHE = os.path.join(STATE_DIR, "subscriptions_cache.json")
SPEED_CACHE = os.path.join(STATE_DIR, "speed_cache.json")
RANK_HISTORY = os.path.join(STATE_DIR, "wl_rank_history.json")
FRESHNESS = os.path.join(STATE_DIR, "wl_checker_freshness.json")
XRAY_BIN = os.environ.get("WL_XRAY_BIN", "/usr/local/bin/xray")

V2WHITELIST_SUBS_URL = "https://raw.githubusercontent.com/NullCoreDeveloper/v2whitelist/master/subscriptions.json"

PRIORITY_ORDER = [
    "def_rkp_whitelist",
    "def_vlessforu",
    "def_kort_white",
    "def_white_cidr_ru",
    "pulseproxy_wl",
    "igareck_checked",
    "igareck_mob150",
    "coloramamoe_sni",
    "coloramamoe_wl",
    "wlunlocker_all",
    "void_bypass",
    "byewhitelists2",
    "aetris_wl_lite",
    "flarefeed_ru",
    "aviamasters_ru",
    "rkpchannel_wl",
    "def_scarlet_bs",
    "def_pizduk_wl",
    "def_airlink_whitelist",
    "def_zieng_universal",
    "zieng2_gh",
]

EXTRA_WL_SOURCES = [
    ("pulseproxy_wl", [
        "https://raw.githubusercontent.com/pie-with-jam/PulseProxy/main/githubmirror/30.txt",
        "https://raw.githubusercontent.com/pie-with-jam/PulseProxy/main/githubmirror/ru-whitelist.txt",
    ]),
    ("wlunlocker_all", ["https://raw.githubusercontent.com/wlunlocker/vpn-configs/main/whitelist_all.txt"]),
    ("void_bypass", ["https://raw.githubusercontent.com/VOID-Anonymity/V.O.I.D-VPN_Bypass/main/url_work.txt"]),
    ("byewhitelists2", ["https://raw.githubusercontent.com/ByeWhiteLists/ByeWhiteLists2/main/ByeWhiteLists2.txt"]),
    ("coloramamoe_sni", ["https://raw.githubusercontent.com/coloramamoe/vless-parser/main/githubmirror/ru-sni-best-vless.txt"]),
    ("coloramamoe_wl", ["https://raw.githubusercontent.com/coloramamoe/vless-parser/main/githubmirror/whitelist-vless.txt"]),
    ("aetris_wl_lite", ["https://raw.githubusercontent.com/flaafix/AetrisVPN-white-list-lite/main/AetrisVPN.txt"]),
    ("flarefeed_ru", ["https://vless.svinakraft.workers.dev/ru.txt"]),
    ("igareck_checked", ["https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/WHITE-CIDR-RU-checked.txt"]),
    ("igareck_mob150", ["https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/Vless-Reality-White-Lists-Rus-Mobile.txt"]),
    ("aviamasters_ru", ["https://raw.githubusercontent.com/aviamastersgh/vpn-free-russia/main/ru_configs.txt"]),
    ("rkpchannel_wl", ["https://raw.githubusercontent.com/RKPchannel/RKP_bypass_configs/main/whitelist.txt"]),
    ("zieng2_gh", ["https://raw.githubusercontent.com/zieng2/wl/main/vless_universal.txt"]),
]

MIN_SPEED_MBPS = 10.0
MAX_SERVERS = 10
MAX_204_TEST = 4000          # потолок снят: проверяем всех TCP-живых кандидатов
SPEED_PAYLOAD_BYTES = 2500000
PASS_CACHE_TTL = 30 * 60
FAIL_CACHE_TTL = 60 * 60
MAX_FRESH_SPEED_COLD = 120
MAX_FRESH_SPEED_WARM = 80
TARGET_ALIVE_POOL = 25
BATCH_SIZE = 80              # outbounds на один инстанс xray (бережём 768 МБ RAM)
PROBE_THREADS = 32
SPEED_THREADS = 10
SOURCE_HOST = os.environ.get("WL_SOURCE_HOST", "home-checker")

SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE


def fetch_url(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": "v2rayNG/1.8.5"})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return r.read().decode("utf-8", errors="ignore")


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


def load_wl_sources():
    sources = []
    data = None
    try:
        raw = fetch_url(V2WHITELIST_SUBS_URL, timeout=10)
        data = json.loads(raw)
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(SUBS_CACHE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        if os.path.exists(SUBS_CACHE):
            with open(SUBS_CACHE, "r", encoding="utf-8") as f:
                data = json.load(f)

    if data:
        for s in data.get("subscriptions", []):
            if s.get("enabled", True) and "WHITELIST" in s.get("targetScenarios", []):
                sources.append((s.get("id", "wl"), s.get("urls", [])))

    existing_urls = {u for _, urls in sources for u in urls}
    for sid, urls in EXTRA_WL_SOURCES:
        if not any(u in existing_urls for u in urls):
            sources.append((sid, urls))

    prio_idx = {sid: i for i, sid in enumerate(PRIORITY_ORDER)}
    sources.sort(key=lambda x: prio_idx.get(x[0], 999))
    return sources


def load_speed_cache():
    now = time.time()
    if not os.path.exists(SPEED_CACHE):
        return {}
    try:
        with open(SPEED_CACHE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        # prune expired entries > 12h
        return {k: v for k, v in raw.items() if now - v.get("tested_at", 0) < 12 * 3600}
    except Exception:
        return {}


def save_speed_cache(cache):
    tmp = SPEED_CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)
    os.replace(tmp, SPEED_CACHE)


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


def tcp_check(cand, timeout=1.3):
    try:
        t0 = time.monotonic()
        with socket.create_connection((cand["host"], cand["port"]), timeout=timeout):
            cand["tcp_ms"] = int((time.monotonic() - t0) * 1000)
            return True
    except Exception:
        return False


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


def xray_test_cfg(cfg):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
        json.dump(cfg, tf)
        path = tf.name
    try:
        p = subprocess.run([XRAY_BIN, "run", "-test", "-c", path], capture_output=True, text=True, timeout=8)
        return p.returncode == 0
    except Exception:
        return False
    finally:
        if os.path.exists(path):
            os.unlink(path)


def filter_valid_xray_cands(cands, base_port=24000):
    if not cands:
        return []
    if xray_test_cfg(build_xray_cfg(cands, base_port)):
        return cands
    if len(cands) == 1:
        return []
    mid = len(cands) // 2
    return filter_valid_xray_cands(cands[:mid], base_port) + filter_valid_xray_cands(cands[mid:], base_port + mid)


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


def iso_to_flag(iso):
    if not iso or len(iso) != 2 or not iso.isalpha():
        return None
    iso = iso.upper()
    return chr(0x1F1E6 + ord(iso[0]) - ord("A")) + chr(0x1F1E6 + ord(iso[1]) - ord("A"))


def extract_flag(remark, exit_iso=None):
    f = iso_to_flag(exit_iso)
    if f and exit_iso.upper() != "RU":
        return f
    m = re.search(r"[\U0001F1E6-\U0001F1FF]{2}", remark or "")
    if m:
        return m.group(0)
    if f:
        return f
    return "🌐"


def format_wl_uri(uri, label):
    base = uri.split("#", 1)[0]
    return f"{base}#{urllib.parse.quote(label)}"


def run_check():
    os.makedirs(STATE_DIR, exist_ok=True)
    t_start = time.monotonic()
    now = time.time()
    sources = load_wl_sources()
    speed_cache = load_speed_cache()
    observed = {}
    previous_keys = []
    try:
        with open(OUT_TXT, encoding="utf-8") as previous:
            for line in previous:
                candidate = parse_vless(line)
                if candidate:
                    previous_keys.append(candidate["key_str"])
    except OSError:
        pass

    cands_map = {}
    fetched_sources = []
    for sid, urls in sources:
        for u in urls:
            try:
                raw = fetch_url(u, timeout=8)
                lines = decode_sub_text(raw)
                cnt = 0
                for line in lines:
                    parsed = parse_vless(line)
                    if parsed:
                        k = parsed["key"]
                        if k not in cands_map:
                            parsed["source"] = sid
                            cands_map[k] = parsed
                            cnt += 1
                fetched_sources.append({"id": sid, "added": cnt})
                break
            except Exception:
                continue

    all_cands = list(cands_map.values())
    print(f"[i] sources: {len(sources)}, unique candidates: {len(all_cands)}", flush=True)

    # Step 1: fast parallel TCP pre-check (0 payload bytes)
    tcp_alive = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=120) as ex:
        futs = {ex.submit(tcp_check, c, 1.3): c for c in all_cands}
        for fut in concurrent.futures.as_completed(futs):
            if fut.result():
                tcp_alive.append(futs[fut])
            else:
                observed[futs[fut]["key_str"]] = False

    prio_idx = {sid: i for i, sid in enumerate(PRIORITY_ORDER)}
    # Prioritize previously passed cached nodes first, then priority sources, then TCP latency
    def _tcp_sort_key(x):
        ce = speed_cache.get(x["key_str"])
        cached_good = 0 if (ce and ce.get("passed") and (now - ce.get("tested_at", 0) < PASS_CACHE_TTL)) else 1
        return (cached_good, prio_idx.get(x["source"], 999), x.get("tcp_ms", 9999))

    tcp_alive.sort(key=_tcp_sort_key)
    by_src = {}
    for x in tcp_alive:
        by_src.setdefault(x["source"], []).append(x)
    src_order = sorted(by_src.keys(), key=lambda s: prio_idx.get(s, 999))
    tcp_to_test = []
    pos = 0
    while len(tcp_to_test) < MAX_204_TEST:
        added_any = False
        for s in src_order:
            lst = by_src[s]
            if pos < len(lst):
                tcp_to_test.append(lst[pos])
                added_any = True
                if len(tcp_to_test) >= MAX_204_TEST:
                    break
        if not added_any:
            break
        pos += 1

    print(f"[i] tcp alive: {len(tcp_alive)}, to 204-test: {len(tcp_to_test)}", flush=True)
    # Step 2: test every TCP-alive candidate in bisected batches (~2 KB per server)
    alive_204 = []
    base_port = 24100
    for i in range(0, len(tcp_to_test), BATCH_SIZE):
        chunk = tcp_to_test[i:i+BATCH_SIZE]
        valid = filter_valid_xray_cands(chunk, base_port)
        if not valid:
            continue
        cfg = build_xray_cfg(valid, base_port)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(cfg, tf)
            cfg_path = tf.name
        proc = subprocess.Popen([XRAY_BIN, "run", "-c", cfg_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(0.8)
            if proc.poll() is not None:
                continue
            def _probe(item):
                idx, c = item
                res = curl_probe(base_port + idx, "https://cp.cloudflare.com/generate_204", timeout=6)
                if res and res[0] in (200, 204):
                    c["ttfb_ms"] = int(res[2] * 1000)
                    return c
                return None
            with concurrent.futures.ThreadPoolExecutor(max_workers=PROBE_THREADS) as ex:
                for candidate, res in zip(valid, ex.map(_probe, enumerate(valid))):
                    observed[candidate["key_str"]] = res is not None
                    if res:
                        alive_204.append(res)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
            if os.path.exists(cfg_path):
                os.unlink(cfg_path)
    print(f"[i] xray 204 alive: {len(alive_204)}", flush=True)

    # Step 3: Split alive_204 into (A) valid cached good servers (lightweight YouTube 204 re-verify only)
    # and (B) uncached candidates that need fresh 650 KB speed measurement.
    cached_verify = []
    fresh_cands = []
    for c in alive_204:
        ce = speed_cache.get(c["key_str"])
        if ce:
            age = now - ce.get("tested_at", 0)
            if ce.get("passed") and age < PASS_CACHE_TTL:
                c["cached_speed"] = ce["speed_mbps"]
                c["cached_iso"] = ce.get("exit_iso", "")
                cached_verify.append(c)
                continue
            if (not ce.get("passed")) and age < FAIL_CACHE_TTL:
                continue
        fresh_cands.append(c)

    fresh_cands.sort(key=lambda x: (prio_idx.get(x["source"], 999), x.get("ttfb_ms", 9999)))
    max_fresh = MAX_FRESH_SPEED_WARM if len(cached_verify) >= TARGET_ALIVE_POOL else MAX_FRESH_SPEED_COLD
    fresh_to_test = fresh_cands[:max_fresh]
    print(f"[i] cached reverify: {len(cached_verify)}, fresh speed candidates: {len(fresh_to_test)}", flush=True)

    tested_speed = []
    # 3A: Lightweight re-verify of cached-good servers (YouTube generate_204 = ~2 KB, no speed download!)
    if cached_verify:
        v_port = 24250
        # Test in batches of up to 40
        for i in range(0, len(cached_verify), 40):
            batch = cached_verify[i:i+40]
            cfg = build_xray_cfg(batch, v_port)
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
                json.dump(cfg, tf)
                cfg_path = tf.name
            proc = subprocess.Popen([XRAY_BIN, "run", "-c", cfg_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                time.sleep(0.8)
                if proc.poll() is not None:
                    continue
                def _reverify(item):
                    idx, c = item
                    p = v_port + idx
                    yt = curl_probe(p, "https://www.youtube.com/generate_204", timeout=5)
                    if not yt or yt[0] not in (200, 204):
                        return None
                    c["speed_mbps"] = c["cached_speed"]
                    c["exit_iso"] = c["cached_iso"]
                    c["from_cache"] = True
                    return c
                with concurrent.futures.ThreadPoolExecutor(max_workers=20) as ex:
                    for candidate, res in zip(batch, ex.map(_reverify, enumerate(batch))):
                        observed[candidate["key_str"]] = res is not None
                        if res:
                            tested_speed.append(res)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except Exception:
                    proc.kill()
                if os.path.exists(cfg_path):
                    os.unlink(cfg_path)

    # 3B: Fresh speed-test (650 KB) for uncached candidates
    fresh_tested_cnt = 0
    if fresh_to_test:
        s_port = 24350
        cfg = build_xray_cfg(fresh_to_test, s_port)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(cfg, tf)
            cfg_path = tf.name
        proc = subprocess.Popen([XRAY_BIN, "run", "-c", cfg_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(0.8)
            speed_probe_started = proc.poll() is None
            def _speed(item):
                idx, c = item
                p = s_port + idx
                res = curl_probe(p, f"https://speed.cloudflare.com/__down?bytes={SPEED_PAYLOAD_BYTES}", timeout=8)
                if not res or res[0] != 200 or res[1] < 250000 or res[2] <= 0.05:
                    return (c["key_str"], False, 0.0, "", None)
                xfer_time = max(res[2] - 0.9 * res[3], 0.2)
                mbps = (res[1] * 8.0) / (xfer_time * 1_000_000.0)
                if mbps < MIN_SPEED_MBPS:
                    return (c["key_str"], False, round(mbps, 1), "", None)
                yt = curl_probe(p, "https://www.youtube.com/generate_204", timeout=5)
                if not yt or yt[0] not in (200, 204):
                    return (c["key_str"], False, round(mbps, 1), "", None)
                iso = curl_probe(p, "https://ifconfig.co/country-iso", timeout=4, with_body=True)
                exit_iso = (iso or "").strip()[:2].upper() if iso and len(iso.strip()) == 2 else ""
                if exit_iso == "RU":
                    ig = curl_probe(p, "https://www.instagram.com/", timeout=5, head_only=True)
                    if not ig or ig[0] not in (200, 301, 302):
                        return (c["key_str"], False, round(mbps, 1), exit_iso, None)
                c["speed_mbps"] = round(mbps, 1)
                c["exit_iso"] = exit_iso
                c["from_cache"] = False
                return (c["key_str"], True, c["speed_mbps"], exit_iso, c)

            with concurrent.futures.ThreadPoolExecutor(max_workers=SPEED_THREADS) as ex:
                for kstr, passed, spd, iso, c_obj in ex.map(_speed, enumerate(fresh_to_test)):
                    fresh_tested_cnt += 1
                    if speed_probe_started:
                        observed[kstr] = passed
                    speed_cache[kstr] = {
                        "passed": passed,
                        "speed_mbps": spd,
                        "exit_iso": iso,
                        "tested_at": now,
                    }
                    if passed and c_obj:
                        tested_speed.append(c_obj)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
            if os.path.exists(cfg_path):
                os.unlink(cfg_path)

    save_speed_cache(speed_cache)
    history = update_history(read_json(RANK_HISTORY), observed, now)
    write_json(RANK_HISTORY, history)
    tested_speed = rank_candidates(tested_speed, history, previous_keys, speed_cache, now, PASS_CACHE_TTL)

    # Pick up to MAX_SERVERS with distinct hosts first
    selected = []
    seen_hosts = set()
    for c in tested_speed:
        if c["host"] in seen_hosts:
            continue
        selected.append(c)
        seen_hosts.add(c["host"])
        if len(selected) >= MAX_SERVERS:
            break
    if len(selected) < MAX_SERVERS:
        for c in tested_speed:
            if c not in selected:
                selected.append(c)
                if len(selected) >= MAX_SERVERS:
                    break

    wl_lines = []
    selected_meta = []
    for i, c in enumerate(selected, 1):
        flag = extract_flag(c["remark"], c.get("exit_iso"))
        label = f"⚪ LTE · Белые списки {i} {flag}"
        final_uri = format_wl_uri(c["uri"], label)
        wl_lines.append(final_uri)
        selected_meta.append({
            "index": i,
            "label": label,
            "source": c["source"],
            "host": c["host"],
            "port": c["port"],
            "net": c["net"],
            "sec": c["sec"],
            "exit_iso": c.get("exit_iso", ""),
            "tcp_ms": c.get("tcp_ms"),
            "ttfb_ms": c.get("ttfb_ms"),
            "speed_mbps": c["speed_mbps"],
            "from_cache": c.get("from_cache", False),
            "orig_remark": c["remark"],
            "uri": final_uri,
        })

    if wl_lines or not os.path.exists(OUT_TXT):
        tmp_txt = OUT_TXT + ".tmp"
        with open(tmp_txt, "w", encoding="utf-8") as f:
            f.write("\n".join(wl_lines) + ("\n" if wl_lines else ""))
        os.replace(tmp_txt, OUT_TXT)

    status = {
        "updated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_host": SOURCE_HOST,
        "run_mode": "aggressive",
        "elapsed_sec": round(time.monotonic() - t_start, 1),
        "sources_fetched": len(fetched_sources),
        "total_unique": len(all_cands),
        "tcp_alive": len(tcp_alive),
        "xray_204_tested": len(tcp_to_test),
        "xray_204_alive": len(alive_204),
        "cached_reverified": len(cached_verify),
        "fresh_speed_tested": fresh_tested_cnt,
        "passed_speed_10mbps_yt": len(tested_speed),
        "selected_count": len(selected_meta),
        "selected": selected_meta,
        "all_10mbps": [
            {
                "source": c["source"],
                "host": c["host"],
                "exit_iso": c.get("exit_iso", ""),
                "speed_mbps": c["speed_mbps"],
                "ttfb_ms": c.get("ttfb_ms"),
                "from_cache": c.get("from_cache", False),
                "remark": c["remark"],
            }
            for c in tested_speed
        ],
    }
    tmp_json = OUT_JSON + ".tmp"
    with open(tmp_json, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=2)
    os.replace(tmp_json, OUT_JSON)
    print(json.dumps({k: v for k, v in status.items() if k != "selected"}, ensure_ascii=False, indent=2))
    for m in selected_meta:
        print(f"SELECTED: {m['label']} | {m['source']} | {m['host']}:{m['port']} | exit={m['exit_iso']} | {m['speed_mbps']} Mbps | cached={m['from_cache']}")

    return len(selected_meta)


if __name__ == "__main__":
    selection_status(run_check, FRESHNESS)
