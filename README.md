# wl-checker — WL (white list) checker for VLESS subscriptions

Инструмент собирает бесплатные подписки «белых списков / LTE», проверяет
кандидатов через xray (TCP, HTTP 204, скорость, стабильность), ранжирует их и
публикует готовый список `vless://` на приёмном сервере. Панель 3x-ui с
вкладкой «Белые списки» (см. **[Yar1klamer/3x-ui](https://github.com/Yar1klamer/3x-ui)**)
читает этот список и показывает его в удобном виде.

**English (short).** A self-hosted checker + receiver + subscription aggregator
for VLESS `vless://` links from public whitelist sources. It selects the best
alive servers with xray probes, ranks them by reliability, pushes an atomically
validated list to the receiver over SSH, and exposes it through a local
subscription aggregator. All infrastructure-specific values are configurable via
environment variables.

## Состав репозитория

```
checker/          # запускается на машине с xray (домашний сервер / LXC / VPS)
  checker.py        # сбор подписок, замеры, отбор, запись wl_links.txt + wl_status.json
  wl_ranking.py     # история надёжности (48 ч), ранжирование, метка свежести прогона
  push.py           # отправка JSON по SSH на приёмный сервер (wl-receive.py)
  run.sh            # обёртка: flock + checker.py + push.py
  check_links.py    # валидатор vless:// и санитайзер перед публикацией (без сети)
receiver/         # запускается на приёмном сервере рядом с 3x-ui
  wl-receive.py     # приём JSON из stdin, строгая проверка, атомарная запись
  aggregator.py     # локальный HTTPS-прокси подписки 3x-ui + добавление WL-ссылок
  wl_freshness_probe.py # проверка доставки WL через обычную HTTPS-подписку
systemd/          # готовые unit-файлы
tests/            # офлайн-тесты (без сети и без xray)
scripts/          # проверка контрольных сумм
docs/             # ARCHITECTURE.md, DEPLOY.md, SANITIZATION.md
```

## Как это работает

1. **checker.py** скачивает публичные списки-источники (`V2WHITELIST_SUBS_URL`,
   `EXTRA_WL_SOURCES` в коде), парсит `vless://`, проверяет TCP-связность, HTTP
   204 через локальный xray, скорость (Мбит/с ≥ 10) и стабильность.
2. **wl_ranking.py** хранит ограниченную историю наблюдений (48 часов, до 12
   меток на профиль) и сортирует живых кандидатов по надёжности, скорости,
   задержке и свежести замера. Лучшие `MAX_SERVERS` (10) попадают в
   `wl_links.txt`; ярлык содержит только номер и флаг страны — скорость в
   название не пишется.
3. **push.py** отправляет `links + status + checker_freshness` по SSH
   (`BatchMode`, `IdentitiesOnly`, ключ и адрес задаются окружением).
4. **wl-receive.py** (на приёмном сервере через `ForceCommand`/`command=`)
   валидирует JSON, проверяет ссылки и метку, перепроверяет страну выхода через
   xray и атомарно заменяет `wl_links.txt`, `wl_remote_status.json`,
   `last_remote_push.ts`. При любой ошибке предыдущая рабочая версия остаётся.
5. **aggregator.py** проксирует подписку 3x-ui и дописывает WL-ссылки; на
   `/health` отдаёт `{"ok":true,"wl_count":N}`.
6. **wl_freshness_probe.py** (юнит `wl-sub-freshness.timer`, каждые 5 минут)
   проверяет, что опубликованный список доставляется через HTTPS-подписку и
   что базовые профили (`ws`, `xhttp`, `grpc`) на месте; пишет
   `wl_freshness.json`.

Подробнее — [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), установка —
[docs/DEPLOY.md](docs/DEPLOY.md).

## Быстрый старт (проверка без сети)

```bash
python3 -m unittest tests/test_public.py -v
python3 checker/check_links.py examples/wl_links.example.txt  # пример чистой ссылки
```

## Требования

- Python 3.10+ (проверялось на 3.13), стандартная библиотека, `curl` для
  `wl-receive.py`;
- xray (`WL_XRAY_BIN`) на стороне чекера и приёмника;
- `ssh` с ключом на стороне чекера; `ForceCommand`/`command=` на приёмнике;
- 3x-ui с SQLite-базой `/etc/x-ui/x-ui.db` (путь `WL_XUI_DB`) для probe.

## Безопасность и приватность

- В репозитории нет IP-адресов, доменов, логинов и ключей конкретной
  инфраструктуры — см. [docs/SANITIZATION.md](docs/SANITIZATION.md) и
  [SECURITY.md](SECURITY.md).
- `check_links.py` отказывается публиковать список с запрещёнными словами,
  приватными IP, битыми UUID/портами.
- В `wl_links.txt` пишутся публичные адреса выбранных узлов из открытых
  источников; ничего пользовательского туда не попадает.

## Лицензия

MIT — см. [LICENSE](LICENSE).
