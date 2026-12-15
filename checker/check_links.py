#!/usr/bin/env python3
"""Валидатор и санитайзер WL-списка vless:// перед публикацией.

Проверяет каждую строку файла (или stdin) и завершается с кодом 1, если
найдено хотя бы одно нарушение:
  * строка не является корректной ссылкой vless:// (схема, uuid, host, port);
  * в тексте встречается запрещённое слово из вашего списка (передаётся через
    --forbid или переменную окружения WL_FORBIDDEN=слово1,слово2; по умолчанию
    список пуст — задайте свои имена/домены/логины, которых не должно быть в
    публикуемом списке);
  * в тексте есть приватные/служебные IP-адреса (10/8, 172.16/12, 192.168/16,
    127/8, 169.254/16, 100.64/10, ::1, fc00::/7, fe80::/10).

Использование:
  WL_FORBIDDEN=example.org,my-login python3 check_links.py wl_links.txt
  python3 check_links.py wl_links.txt --forbid example.org --forbid my-login
  cat wl_links.txt | python3 check_links.py -
Выход: 0 — чисто, 1 — найдены нарушения (печатает номера строк, значения
маскируются, чтобы не светить чужие ключи в логах).
"""
import argparse
import ipaddress
import os
import re
import sys
import urllib.parse
import uuid

DEFAULT_FORBIDDEN = ()


def env_forbidden():
    raw = os.environ.get("WL_FORBIDDEN", "")
    return tuple(w.strip() for w in raw.split(",") if w.strip())
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
HOST_RE = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")


def _is_ip(value):
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


PRIVATE_NETWORKS = tuple(
    ipaddress.ip_network(net)
    for net in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "100.64.0.0/10",
        "0.0.0.0/8",
        "fc00::/7",
        "fe80::/10",
        "::1/128",
    )
)


def _ip_is_private(value):
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return any(ip in net for net in PRIVATE_NETWORKS if net.version == ip.version)


def forbidden_hits(text, words):
    low = text.lower()
    return [w for w in words if w and w.lower() in low]


def private_ip_hits(text):
    hits = []
    for token in re.findall(r"[0-9]{1,3}(?:\.[0-9]{1,3}){3}", text):
        if _ip_is_private(token):
            hits.append(token)
    for token in re.findall(r"\[?[0-9A-Fa-f:]{2,}\]?", text):
        token = token.strip("[]")
        if ":" in token and _is_ip(token) and _ip_is_private(token):
            hits.append(token)
    return sorted(set(hits))


def mask(line):
    if "#" in line:
        base, frag = line.split("#", 1)
        return base[:24] + "…#" + frag[:40]
    return line[:24] + "…"


def check_link(line, idx):
    errors = []
    if not line.startswith("vless://"):
        return ["строка %d: не vless://" % idx]
    if re.search(r"[\x00-\x1f\x7f ]", line):
        errors.append("строка %d: пробелы/управляющие символы" % idx)
    try:
        u = urllib.parse.urlparse(line)
        host = u.hostname
        port = u.port
        user = urllib.parse.unquote(u.username or "")
    except ValueError as exc:
        return ["строка %d: не разбирается (%s)" % (idx, exc)]
    if not UUID_RE.match(user):
        errors.append("строка %d: некорректный UUID" % idx)
    if not host:
        errors.append("строка %d: нет хоста" % idx)
    elif not _is_ip(host) and not HOST_RE.match(host):
        errors.append("строка %d: некорректный хост" % idx)
    if port is None or not (1 <= port <= 65535):
        errors.append("строка %d: некорректный порт" % idx)
    if host and _ip_is_private(host):
        errors.append("строка %d: приватный IP сервера" % idx)
    return errors


def validate(text, forbidden=DEFAULT_FORBIDDEN, allow=()):
    words = [w for w in forbidden if w.lower() not in {a.lower() for a in allow}]
    problems = []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return ["пустой список"]
    for idx, line in enumerate(lines, 1):
        problems.extend(check_link(line, idx))
        for w in forbidden_hits(line, words):
            problems.append("строка %d: запрещённое слово «%s»" % (idx, w))
        ips = private_ip_hits(line)
        if ips:
            problems.append("строка %d: приватные IP в строке (%s)" % (idx, ", ".join(ips[:3])))
        if len(line) > 4096:
            problems.append("строка %d: слишком длинная (%d байт)" % (idx, len(line)))
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description="Валидация и санитайз WL-списка vless://")
    ap.add_argument("path", nargs="?", default="-", help="файл со списком или - (stdin)")
    ap.add_argument("--forbid", action="append", default=None, help="дополнительное запрещённое слово")
    ap.add_argument("--allow-word", action="append", default=[], help="исключение из списка запрещённых слов")
    args = ap.parse_args(argv)
    if args.path == "-":
        text = sys.stdin.read()
    else:
        with open(args.path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    forbidden = list(DEFAULT_FORBIDDEN) + list(env_forbidden()) + list(args.forbid or [])
    problems = validate(text, forbidden=forbidden, allow=args.allow_word)
    if problems:
        for p in problems[:50]:
            print(p, file=sys.stderr)
        print("ИТОГ: найдено проблем: %d" % len(problems), file=sys.stderr)
        return 1
    print("OK: строк %d" % len([ln for ln in text.splitlines() if ln.strip()]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
