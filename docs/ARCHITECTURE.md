# Архитектура WL-контура


## Состав пакета (v2)

| Модуль | Назначение |
|---|---|
| `wl_checker/cli.py` | разбор аргументов, `run`, `print-config`, `healthcheck`, `validate` |
| `wl_checker/config.py` | dataclass `Config`, приоритет defaults → JSON/TOML → env `WL_*` |
| `wl_checker/sources.py` | загрузка/кэш публичного индекса, поиск и фильтрация источников |
| `wl_checker/uri.py` | декодирование подписок, разбор/нормализация `vless://`, фильтрация хостов |
| `wl_checker/network.py` | TCP-предпроверка и curl/SOCKS5-пробы |
| `wl_checker/xray.py` | генерация временного конфига Xray, проверка `-test`, бисекция |
| `wl_checker/speed.py` | оценка пропускной способности и пробы скорости/YouTube/страны |
| `wl_checker/cache.py` | загрузка/сохранение TTL-кэша скорости |
| `wl_checker/ranking.py` | история надёжности, оценки, стабильный порядок, маркер свежести |
| `wl_checker/publish.py` | атомарная локальная запись, необязательный HTTP push-адаптер |
| `wl_checker/pipeline.py` | сквозная оркестрация (`run_check`, `run_with_status`) |
| `wl_checker/validation.py` | офлайн-валидатор ссылок/меток/запрещённых подстрок |
| `wl_checker/models.py` | небольшие dataclass-ы (`ProbeSummary`, `RunResult`) |

Старые скрипты в `checker/` остаются для SSH-push (`push.py`), `check_links.py`, `wl_ranking.py` и как шим совместимости (`checker.py` делегирует `wl_checker.pipeline`).


## Роли

| Компонент | Где запускается | Назначение |
|---|---|---|
| `checker.py` + `wl_ranking.py` | машина с xray (домашний сервер/LXC/VPS) | сбор и ранжирование WL-кандидатов |
| `push.py` + `run.sh` | там же | отправка результата по SSH на приёмник |
| `wl-receive.py` | приёмный сервер (через `ForceCommand` SSH-пользователя) | валидация и атомарная запись файлов |
| `aggregator.py` | приёмный сервер, локально | прокси подписки 3x-ui + WL-ссылки |
| `wl_freshness_probe.py` | приёмный сервер | контроль публикации и HTTPS-доставки |

## Поток данных

```
публичные списки (github raw / vless-подписки)
        │
        ▼
 checker.py  ──►  xray (TCP / HTTP 204 / POST 2.5 МБ / стабильность)
        │
        ▼
 wl_links.txt, wl_status.json, wl_checker_freshness.json, wl_rank_history.json
        │
        ▼  push.py: ssh (stdin = JSON) + wl_checker_freshness
 wl-receive.py  ──►  wl_links.txt, wl_remote_status.json, last_remote_push.ts
        │
        ▼
 aggregator.py (127.0.0.1:WL_LISTEN_PORT) ──► nginx ──► клиентская подписка
        │
        ▼
 3x-ui вкладка «Белые списки» (читает state-каталог, пишет настройки и статистику в state-каталог)
```

## Файлы состояния (`WL_STATE_DIR`, по умолчанию `/var/lib/wl-sub`)

| Файл | Кто пишет | Содержимое |
|---|---|---|
| `wl_links.txt` | checker / receiver | итоговые `vless://`-ссылки, по одной в строке, метка `⚪ LTE · Белые списки N XX` |
| `wl_status.json` | checker | кандидаты, замеры, причина отбора, `selected_count`, `source_host` |
| `wl_remote_status.json` | receiver | последний принятый пуш: `source_host`, `pushed_at_utc`, `count`, `status` (включая `checker_freshness`) |
| `wl_checker_freshness.json` | `wl_ranking.selection_status` | `started_at_utc`, `completed_at_utc`, `last_success_at_utc`, `result` (`ok`/`empty`/`error`), `selected_count`, `elapsed_sec` |
| `wl_rank_history.json` | `wl_ranking` | хэш→события `[epoch, bool]`, окно 48 ч, до 12 меток на профиль, до 4096 профилей |
| `subscriptions_cache.json` | checker | кэш источников подписок |
| `speed_cache.json` | checker | кэш замеров скорости (TTL 30/60 мин) |
| `last_remote_push.ts` | receiver | epoch-время последнего успешного пуша |
| `wl_freshness.json` | freshness probe | состояние публикации и HTTPS-проверки |
| `checker_config.json` | 3x-ui WL-вкладка | конфигурация `wl-checker` (лимиты, источники, пресеты); читается автоматически из `state_dir` |
| `panel-settings.json` | 3x-ui WL-вкладка | источники, пресеты, WL-тумблеры пользователей |
| `wl-usage.json` | 3x-ui WL-вкладка | статистика запросов подписки (`subId`, IP/UA, WL, пресет) |

## Правила отбора

- Минимальная скорость — `MIN_SPEED_MBPS = 10.0` Мбит/с; `MAX_SERVERS = 10`.
- Проба HTTP 204 — до `MAX_204_TEST = 4000` TCP-живых кандидатов (батчи по
  `BATCH_SIZE = 80` outbound-ов xray, `PROBE_THREADS = 32`, `SPEED_THREADS = 10`).
- Свежесть кэша скорости: 30 мин для успешных, 60 мин для неуспешных замеров;
  холодный/тёплый запас — 120/80 профилей, целевой пул живых — 25.
- Ранжирование: `0.70·надёжность + 0.15·скорость + 0.10·TTFB + 0.05·свежесть`,
  шаг квантования 0.03; при равенстве сохраняется прежний порядок.

## Приём и атомарность (`wl-receive.py`)

- Входной JSON: `source_host`, `pushed_at_utc`, `links` (строка), `status`.
- Лимиты: ≤ 3 МБ, ≤ 20 ссылок, только `vless://`, без пробелов/управляющих
  символов, обязательны host/port/username, метка по regex
  `⚪ LTE · Белые списки N <флаг>`, слово `mbps` в метке запрещено.
- Страна выхода перепроверяется через локальный xray (SOCKS-порты с
  `WL_PROBE_BASE_PORT`): зарубежные узлы идут первыми, RU — в конце.
- Запись идёт во временный файл + `fsync` + `os.replace`; при ошибке валидации
  `fail()` завершает работу с JSON `{"ok":false,"error":"..."}` и ничего не меняет.

## Проверка свежести (`wl_freshness_probe.py`)

- Читает `subPath` и активные inbound-ы из SQLite (`WL_XUI_DB`, только `mode=ro`).
- Находит активную подписку, у которой есть транспорты `vless/ws`,
  `vless/xhttp` (в т.ч. `splithttp`) и `trojan/grpc`.
- Запрашивает HTTPS-подписку `https://WL_PROBE_HOST:WL_PROBE_PORT/<subPath>` и
  сверяет, что все WL-ссылки и базовые профили доставлены.
- Публикация считается устаревшей через 45 минут (`STALE_SECONDS`).

## Переменные окружения

| Переменная | Где | По умолчанию | Смысл |
|---|---|---|---|
| `WL_STATE_DIR` | все | `/var/lib/wl-sub` | каталог состояния |
| `WL_XRAY_BIN` | checker, receiver | `/usr/local/bin/xray`, `/usr/local/x-ui/bin/xray-linux-amd64` | бинарь xray |
| `WL_SOURCE_HOST` | checker, push | `home-checker` | имя источника в телеметрии |
| `WL_PUSH_TARGET` | push | — (обязательно) | `user@host[:port]` приёмника |
| `WL_PUSH_KEY` | push | `~/.ssh/id_ed25519_wlrecv` | SSH-ключ |
| `WL_KNOWN_HOSTS` | push | `~/.ssh/known_hosts` | known_hosts |
| `WL_PUSH_LOG` | push | `/var/log/wl-checker/push.log` | журнал пуша |
| `WL_PUSH_ATTEMPTS` | push | `3` | число попыток |
| `WL_DEFAULT_SOURCE_HOST` | receiver | `home-checker` | fallback имени источника |
| `WL_RECEIVE_LOG` | receiver | `/var/log/wl-receive.log` | журнал приёмника |
| `WL_PROBE_BASE_PORT` | receiver | `24600` | первый локальный SOCKS-порт проверки страны |
| `WL_UPSTREAM` | aggregator | `https://127.0.0.1:45220` | upstream подписки 3x-ui |
| `WL_FILE` | aggregator | `/var/lib/wl-sub/wl_links.txt` | файл WL-ссылок |
| `WL_LISTEN_HOST` / `WL_LISTEN_PORT` | aggregator | `127.0.0.1` / `45221` | адрес прослушивания |
| `WL_PROBE_HOST` / `WL_PROBE_PORT` | freshness probe | — / `443` | домен и порт панели |
| `WL_XUI_DB` | freshness probe | `/etc/x-ui/x-ui.db` | база 3x-ui |

## Ограничения

- Ссылки в WL-списках — публичные узлы из открытых источников; их доступность
  и скорость не гарантируются.
- `checker.py` требует xray и сетевой доступ; офлайн-тесты покрывают только
  ранжирование, валидатор, агрегатор и probe-разбор.
- Вкладка 3x-ui читает файлы состояния, а настройки (`panel-settings.json`,
  `checker_config.json`) и статистику (`wl-usage.json`) пишет в state-каталог;
  источник правды для WL-ссылок — файлы чекера/приёмника.
