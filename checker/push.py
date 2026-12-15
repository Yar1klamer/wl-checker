#!/usr/bin/env python3
"""Отправка готового списка WL-серверов с чекера на приёмный сервер по SSH.

Транспорт: ssh под ограниченным ключом (на приёмной стороне ForceCommand
запускает wl-receive.py). На домашнем роутере не нужно открывать порты, а
root-пароль приёмного сервера на чекере не хранится.

Обязательные переменные окружения:
  WL_PUSH_TARGET  user@host[:port] приёмного сервера, например wlrecv@panel.example.com

Необязательные переменные:
  WL_STATE_DIR    каталог состояния (default: /var/lib/wl-sub)
  WL_PUSH_KEY     путь к приватному SSH-ключу (default: ~/.ssh/id_ed25519_wlrecv)
  WL_KNOWN_HOSTS  known_hosts для ssh (default: ~/.ssh/known_hosts)
  WL_PUSH_LOG     файл журнала (default: /var/log/wl-checker/push.log)
  WL_SOURCE_HOST  имя чекера в телеметрии (default: home-checker)
  WL_PUSH_ATTEMPTS число попыток (default: 3)
"""
import json
import os
import subprocess
import sys
import time

STATE_DIR = os.environ.get("WL_STATE_DIR", "/var/lib/wl-sub")
LINKS = os.path.join(STATE_DIR, "wl_links.txt")
STATUS = os.path.join(STATE_DIR, "wl_status.json")
KEY = os.path.expanduser(os.environ.get("WL_PUSH_KEY", "~/.ssh/id_ed25519_wlrecv"))
REMOTE = os.environ.get("WL_PUSH_TARGET", "")
KNOWN_HOSTS = os.path.expanduser(os.environ.get("WL_KNOWN_HOSTS", "~/.ssh/known_hosts"))
LOG = os.environ.get("WL_PUSH_LOG", "/var/log/wl-checker/push.log")
SOURCE_HOST = os.environ.get("WL_SOURCE_HOST", "home-checker")
ATTEMPTS = int(os.environ.get("WL_PUSH_ATTEMPTS", "3"))


def log(msg):
    line = time.strftime("%Y-%m-%dT%H:%M:%S%z") + " " + msg
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def main():
    if not REMOTE:
        log("[push] не задан WL_PUSH_TARGET (user@host) — отправлять некуда")
        return 2
    if not os.path.exists(LINKS):
        log("[push] нет %s — отправлять нечего" % LINKS)
        return 1
    with open(LINKS, "r", encoding="utf-8") as f:
        links = f.read().strip()
    if not links or "vless://" not in links:
        log("[push] список пустой/битый — отказ от отправки (на сервере остаётся прежний)")
        return 1

    status = {}
    try:
        with open(STATUS, "r", encoding="utf-8") as f:
            status = json.load(f)
    except Exception:
        pass

    try:
        with open(os.path.join(STATE_DIR, "wl_checker_freshness.json"), encoding="utf-8") as f:
            freshness = json.load(f)
    except (OSError, ValueError):
        log("[push] отсутствует метка завершённого отбора")
        return 1
    if (freshness.get("result") != "ok"
            or freshness.get("selected_count") != len(links.splitlines())
            or status.get("selected_count") != freshness.get("selected_count")):
        log("[push] свежий отбор не дал валидный список — опубликованная версия сохранена")
        return 1
    status["checker_freshness"] = freshness

    payload = json.dumps({
        "source_host": SOURCE_HOST,
        "pushed_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "links": links,
        "status": status,
    }, ensure_ascii=False)

    cmd = [
        "ssh", "-i", KEY, "-p", "22",
        "-o", "BatchMode=yes",
        "-o", "IdentitiesOnly=yes",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "UserKnownHostsFile=" + KNOWN_HOSTS,
        "-o", "ConnectTimeout=15",
        "-o", "ServerAliveInterval=10",
        "-o", "ServerAliveCountMax=3",
        REMOTE,
    ]
    if ":" in REMOTE.split("@")[-1]:
        host, _, port = REMOTE.rpartition(":")
        cmd[cmd.index("-p") + 1] = port
        cmd[-1] = host

    for attempt in range(1, ATTEMPTS + 1):
        t0 = time.monotonic()
        try:
            p = subprocess.run(cmd, input=payload, capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            log("[push] попытка %d/%d: таймаут ssh" % (attempt, ATTEMPTS))
            time.sleep(5 * attempt)
            continue
        dt = round(time.monotonic() - t0, 2)
        out = (p.stdout or "").strip()
        err = (p.stderr or "").strip()
        ok = False
        try:
            res = json.loads(out.splitlines()[-1]) if out else {}
            ok = bool(res.get("ok")) and int(res.get("written", 0)) >= 1
            written = res.get("written")
            error = res.get("error")
        except Exception:
            written, error = None, out or err
        if p.returncode == 0 and ok:
            log("[push] OK: отправлено %s профилей за %ss (попытка %d)" % (written, dt, attempt))
            return 0
        log("[push] попытка %d/%d провалилась rc=%d %ss out=%r err=%r"
            % (attempt, ATTEMPTS, p.returncode, dt, out[-300:], err[-300:]))
        time.sleep(5 * attempt)
    log("[push] ВСЕ попытки провалились")
    return 1


if __name__ == "__main__":
    sys.exit(main())
