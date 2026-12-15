#!/usr/bin/env python3
"""Приёмник WL-списка на приёмном VPS (запускается по SSH-ключу через ForceCommand).

Читает JSON из stdin, строго валидирует и атомарно подменяет:
  $WL_STATE_DIR/wl_links.txt          - список vless:// для aggregator.py
  $WL_STATE_DIR/wl_remote_status.json - телеметрия прогона внешнего чекера
  $WL_STATE_DIR/last_remote_push.ts   - метка свежести для failover-логики
Печатает в stdout ровно одну JSON-строку {"ok":true,"written":N} либо {"ok":false,"error":"..."}.

Environment variables:
  WL_STATE_DIR         state directory (default: /var/lib/wl-sub)
  WL_RECEIVE_LOG       log file (default: /var/log/wl-receive.log)
  WL_XRAY_BIN          xray binary used for exit-country probe
  WL_PROBE_BASE_PORT   first local SOCKS port for the probe (default: 24600)
  WL_DEFAULT_SOURCE_HOST fallback source_host name (default: home-checker)
"""
import json
import os
import re
import sys
import time
import urllib.parse

STATE_DIR = os.environ.get("WL_STATE_DIR", "/var/lib/wl-sub")
LINKS_PATH = os.path.join(STATE_DIR, "wl_links.txt")
STATUS_PATH = os.path.join(STATE_DIR, "wl_remote_status.json")
STAMP_PATH = os.path.join(STATE_DIR, "last_remote_push.ts")
LOG_PATH = os.environ.get("WL_RECEIVE_LOG", "/var/log/wl-receive.log")
MAX_BYTES = 3 * 1024 * 1024
MAX_LINKS = 20
LABEL_RE = re.compile(r"^⚪ LTE · Белые списки \d{1,2} ([\U0001F1E6-\U0001F1FF]{2}|🌐)$")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def log(msg):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S%z"), msg))
    except OSError:
        pass


def fail(msg, code=2):
    log("REJECT: " + msg)
    print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
    sys.exit(code)


# --- Проверка реальной страны выхода и переупорядочивание WL-узлов ---
XRAY_BIN = os.environ.get("WL_XRAY_BIN", "/usr/local/x-ui/bin/xray-linux-amd64")
PROBE_BASE_PORT = int(os.environ.get("WL_PROBE_BASE_PORT", "24600"))


def _iso_flag(iso):
    iso = (iso or "").strip().upper()
    if len(iso) != 2 or not iso.isalpha():
        return "🌐"
    return chr(0x1F1E6 + ord(iso[0]) - ord("A")) + chr(0x1F1E6 + ord(iso[1]) - ord("A"))


def _probe_exits(lines):
    """Возвращает список ISO-кодов выхода (или "" при неудаче) для каждого vless-линка."""
    if not lines:
        return []
    import subprocess
    import tempfile
    outs, ins = [], []
    for i, line in enumerate(lines):
        u = urllib.parse.urlparse(line)
        q = urllib.parse.parse_qs(u.query)
        net = (q.get("type") or ["tcp"])[0]
        sec = (q.get("security") or ["none"])[0]
        ss = {"network": net}
        if sec == "tls":
            ss["security"] = "tls"
            tls = {"serverName": (q.get("sni") or [u.hostname])[0]}
            if q.get("alpn"):
                tls["alpn"] = q["alpn"][0].split(",")
            if q.get("fp"):
                tls["fingerprint"] = q["fp"][0]
            ss["tlsSettings"] = tls
        elif sec == "reality":
            ss["security"] = "reality"
            r = {"serverName": (q.get("sni") or [u.hostname])[0],
                 "publicKey": (q.get("pbk") or [""])[0]}
            if q.get("sid"):
                r["shortId"] = q["sid"][0]
            if q.get("fp"):
                r["fingerprint"] = q["fp"][0]
            ss["realitySettings"] = r
        if net == "ws":
            ws = {"path": (q.get("path") or ["/"])[0]}
            if q.get("host"):
                ws["host"] = q["host"][0]
            ss["wsSettings"] = ws
        elif net in ("xhttp", "splithttp"):
            xh = {"path": (q.get("path") or ["/"])[0], "mode": (q.get("mode") or ["auto"])[0]}
            if q.get("host"):
                xh["host"] = q["host"][0]
            ss["xhttpSettings"] = xh
        elif net == "grpc":
            ss["grpcSettings"] = {"serviceName": (q.get("serviceName") or [""])[0]}
        elif net == "tcp" and q.get("headerType") == ["http"]:
            ss["tcpSettings"] = {"header": {"type": "http"}}
        settings = {"address": u.hostname, "port": u.port or 443,
                    "id": urllib.parse.unquote(u.username or ""), "encryption": "none"}
        if q.get("flow"):
            settings["flow"] = q["flow"][0]
        outs.append({"tag": "n%d" % i, "protocol": "vless",
                     "settings": settings, "streamSettings": ss})
        ins.append({"tag": "i%d" % i, "listen": "127.0.0.1",
                    "port": PROBE_BASE_PORT + i, "protocol": "socks",
                    "settings": {"auth": "noauth"}})
    # Each SOCKS listener must probe its own VLESS profile.
    rules = [
        {"type": "field", "inboundTag": [inbound["tag"]], "outboundTag": outbound["tag"]}
        for inbound, outbound in zip(ins, outs)
    ]
    cfg = {
        "log": {"loglevel": "error"},
        "inbounds": ins,
        "outbounds": outs,
        "routing": {"rules": rules},
    }
    res = [""] * len(lines)
    tmpname = None
    proc = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(cfg, tf)
            tmpname = tf.name
        proc = subprocess.Popen([XRAY_BIN, "run", "-c", tmpname],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.2)
        import concurrent.futures
        def _one(item):
            i, _ = item
            p = PROBE_BASE_PORT + i
            px = "socks5h://127.0.0.1:%d" % p
            # Авторитетный источник для OpenAI — сама Cloudflare (cdn-cgi/trace: loc=XX)
            r = subprocess.run(["curl", "-s", "--max-time", "8", "-x", px,
                                "https://chatgpt.com/cdn-cgi/trace"],
                               capture_output=True, text=True)
            loc = ""
            for ln in (r.stdout or "").splitlines():
                if ln.startswith("loc="):
                    loc = ln[4:].strip()[:2].upper()
            if len(loc) == 2 and loc.isalpha():
                return i, loc
            r = subprocess.run(["curl", "-s", "--max-time", "8", "-x", px,
                                "https://api.country.is/"],
                               capture_output=True, text=True)
            try:
                c = (json.loads(r.stdout or "{}").get("country") or "").strip().upper()
            except Exception:
                c = ""
            return i, (c[:2] if len(c) == 2 and c.isalpha() else "")
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            for i, iso in ex.map(_one, enumerate(lines)):
                res[i] = iso
    except Exception:
        return []
    finally:
        if proc:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
        if tmpname and os.path.exists(tmpname):
            os.unlink(tmpname)
    return res


def _relabel_and_order(clean):
    """Проверяет страну выхода, ставит зарубежные первыми, RU — в конце, перенумеровывает."""
    try:
        isos = _probe_exits(clean)
    except Exception:
        isos = []
    if not isos or len(isos) != len(clean):
        return clean
    items = []
    for line, iso in zip(clean, isos):
        base = line.split("#", 1)[0]
        items.append((iso, base))
    def rank(it):
        iso = it[0]
        return 0 if (iso and iso != "RU") else (1 if not iso else 2)
    items.sort(key=rank)  # стабильно: внутри группы сохраняется порядок пуша
    out = []
    for i, (iso, base) in enumerate(items, 1):
        label = "⚪ LTE · Белые списки %d %s" % (i, _iso_flag(iso))
        out.append("%s#%s" % (base, urllib.parse.quote(label)))
    return out


def main():
    raw = sys.stdin.buffer.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        fail("payload too large")
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        fail("bad json: %s" % exc)

    if not isinstance(data, dict):
        fail("payload is not an object")
    links = data.get("links")
    if not isinstance(links, str):
        fail("links missing")

    lines = [ln.strip() for ln in links.splitlines() if ln.strip()]
    if not lines:
        fail("links empty (refusing to wipe working profiles)")
    if len(lines) > MAX_LINKS:
        fail("too many links: %d" % len(lines))

    clean = []
    for idx, line in enumerate(lines, 1):
        if not line.startswith("vless://"):
            fail("line %d: not vless" % idx)
        if " " in line or CTRL_RE.search(line):
            fail("line %d: whitespace/control chars" % idx)
        try:
            u = urllib.parse.urlparse(line)
        except Exception:
            fail("line %d: unparsable" % idx)
        if not u.hostname or not u.port or not u.username:
            fail("line %d: bad host/port/uuid" % idx)
        label = urllib.parse.unquote(u.fragment or "")
        if not LABEL_RE.match(label):
            fail("line %d: bad label %r" % (idx, label))
        if "mbps" in label.lower():
            fail("line %d: speed leaked into label" % idx)
        clean.append(line)

    os.makedirs(STATE_DIR, exist_ok=True)

    clean = _relabel_and_order(clean)

    tmp = LINKS_PATH + ".incoming"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(clean) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    os.replace(tmp, LINKS_PATH)

    status = data.get("status")
    if not isinstance(status, dict):
        status = {}
    meta = {
        "received_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_host": str(data.get("source_host") or os.environ.get("WL_DEFAULT_SOURCE_HOST", "home-checker"))[:64],
        "pushed_at_utc": str(data.get("pushed_at_utc") or "")[:32],
        "count": len(clean),
        "status": status,
    }
    tmp_status = STATUS_PATH + ".incoming"
    with open(tmp_status, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp_status, 0o644)
    os.replace(tmp_status, STATUS_PATH)

    tmp_stamp = STAMP_PATH + ".incoming"
    with open(tmp_stamp, "w", encoding="utf-8") as f:
        f.write("%d\n" % int(time.time()))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_stamp, STAMP_PATH)

    label_preview = ", ".join(urllib.parse.unquote(l.split("#", 1)[1]) for l in clean[:3])
    log("ACCEPT: %d links (e.g. %s)" % (len(clean), label_preview))
    print(json.dumps({"ok": True, "written": len(clean)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
