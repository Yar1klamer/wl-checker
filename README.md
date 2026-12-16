# wl-checker

[![CI](https://github.com/Yar1klamer/wl-checker/actions/workflows/ci.yml/badge.svg)](https://github.com/Yar1klamer/wl-checker/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB)

**Автономный чекер «белых списков» для VLESS.** Он собирает публичные подписки «белых списков», проверяет, какие серверы реально работают, измеряет скорость и стабильность, поддерживает небольшой ранжированный список актуальным и публикует его в виде обычных ссылок и JSON-телеметрии. Включает необязательный SSH-приёмник/агрегатор: чекер может работать на одной машине (домашняя сеть или мобильный интернет), а результат отдаёт другая машина.

**Парные репозитории:** [Yar1klamer/3x-ui](https://github.com/Yar1klamer/3x-ui) — единый форк 3x-ui с редактируемой вкладкой «Белые списки» (источники и настройки чекеров, WL по пользователям, пресеты приоритета, статистика), и [Yar1klamer/3xui-cascade](https://github.com/Yar1klamer/3xui-cascade) — скрипты развёртывания 3x-ui + Xray.

---

## Возможности

- **Модульный Python-пакет** (`wl_checker/`): конфигурация, источники, разбор URI, сеть, Xray, скорость, кэш, ранжирование, публикация, конвейер, CLI.
- **Честные измерения**: TCP-предпроверка → Xray `generate_204` → загрузка с Cloudflare ≥ 10 Мбит/с → YouTube 204 → страна выхода; для выхода через РФ дополнительно нужна доступность Instagram.
- **Ограниченное состояние**: TTL-кэш скорости, 48-часовая история надёжности (≤12 событий на профиль), атомарная запись.
- **Стабильное ранжирование**: надёжность доминирует, оценки квантуются, прежний порядок разрешает ничьи.
- **CLI**: `wl-checker run`, `--dry-run`, `--once`, `--source`, `--config`, `--verbose`, `--json`, `print-config`, `validate`, `healthcheck`, `--version`.
- **Конфигурация**: JSON или TOML + переопределения переменными `WL_*`; секреты скрываются в `print-config`.
- **Необязательный push-адаптер**: выключен, если не задан `WL_PUSH_URL`; HTTPS + Bearer-токен; loopback HTTP разрешён для тестов.
- **Развёртывание**: systemd-сервис/таймер, Dockerfile + compose, CI (Python 3.10–3.13), 29 офлайн-тестов.
- **Форматы**: JSON-схемы в [`docs/schemas/`](docs/schemas/) и синтетические примеры в [`examples/fixtures/`](examples/fixtures/).
- **Без сторонних runtime-зависимостей** — стандартная библиотека Python, `curl`, Xray-core.

## Как это работает

```text
 публичный WL-индекс ─┐
 extra_sources ───────┴─► загрузка и дедупликация ─► TCP-проверка ─► Xray HTTP 204 ─► скорость + YouTube + страна
                                                                                              │
        wl_links.txt ◄─ метки ◄─ выбор top N ◄─ ранжирование ◄─ история надёжности / TTL-кэш
        wl_status.json
        необязательный HTTPS-push ─► коллектор / SSH-приёмник ─► wl_remote_status.json
```

Подробности: [архитектура](docs/ARCHITECTURE.md) · [конвейер чекера](docs/checker.md) · [конфигурация](docs/configuration.md) · [развёртывание](docs/deployment.md) · [схемы](docs/schemas.md).

## Быстрый старт

```bash
git clone https://github.com/Yar1klamer/wl-checker.git
cd wl-checker
python3 -m pip install -e .          # устанавливает команду `wl-checker`

wl-checker --version
wl-checker --print-config
wl-checker validate examples/wl_links.example.txt

# безопасный тест: временный каталог состояния, без push
wl-checker run --dry-run --verbose

# реальный запуск
sudo mkdir -p /var/lib/wl-sub && sudo chown "$USER" /var/lib/wl-sub
wl-checker run --verbose
```

Требования: Python ≥ 3.10, `curl`, бинарник Xray-core в `/usr/local/bin/xray` (переопределяется через `--config`/`WL_XRAY_BIN`). `wl-checker healthcheck` сообщает о недостающих компонентах.

### Справочник CLI

```text
wl-checker run [--once] [--dry-run] [--source ID]... [--output-dir DIR]
               [--config FILE] [--verbose] [--json] [--no-push]
wl-checker print-config [--config FILE]
wl-checker healthcheck  [--config FILE]
wl-checker validate FILE... [--forbid SUBSTRING]
wl-checker --version | --print-config | --healthcheck | --help
```

Коды выхода: `0` — успех, `1` — ошибка валидации/healthcheck или ошибка выполнения, `2` — ошибка использования CLI.

## Выходные файлы

Каталог по умолчанию: `/var/lib/wl-sub` (задаётся через `state_dir` / `WL_STATE_DIR`).

| Файл | Что содержит |
|---|---|
| `wl_links.txt` | до `max_servers` ссылок `vless://`, метка `⚪ LTE · Белые списки N <flag>`; не меняется, если прогон не нашёл ни одного сервера |
| `wl_status.json` | сводка прогона, метаданные выбранных серверов, все кандидаты, прошедшие проверку скорости |
| `wl_checker_freshness.json` | маркер последнего прогона: метки времени, `result`, `selected_count` |
| `wl_rank_history.json` | ограниченная история надёжности (внутренний) |
| `speed_cache.json` | результаты замеров скорости с TTL (внутренний) |
| `subscriptions_cache.json` | последний успешно загруженный публичный индекс |
| `wl_remote_status.json` | пишет приёмник, а не чекер |
| `checker_config.json` | необязательная конфигурация, которую пишет WL-вкладка 3x-ui; загружается автоматически, если не заданы `--config`/`WL_CONFIG` |

`panel-settings.json` и `wl-usage.json` тоже пишет панель в тот же каталог; чекер их не создаёт.

Схемы: [docs/schemas.md](docs/schemas.md).

## Конфигурация

Минимальный `config.toml`:

```toml
state_dir = "/var/lib/wl-sub"
xray_bin = "/usr/local/bin/xray"
source_host = "my-checker"
min_speed_mbps = 10.0
max_servers = 10
# push_url = "https://collector.example.org/wl/push"
# push_token = "лучше задать через переменную WL_PUSH_TOKEN"
```

Каждый ключ можно задать через переменные окружения `WL_*` (`WL_STATE_DIR`, `WL_XRAY_BIN`, `WL_MIN_SPEED_MBPS`, `WL_MAX_SERVERS`, `WL_PUSH_URL`, `WL_PUSH_TOKEN`, …). Полная таблица: [docs/configuration.md](docs/configuration.md); пример: [`examples/config.example.toml`](examples/config.example.toml).

Когда панель 3x-ui использует этот чекер, её редактируемая [вкладка «Белые списки»](https://github.com/Yar1klamer/3x-ui/blob/main/WL-TAB.md) пишет `checker_config.json` в каталог состояния. `wl-checker` загружает его автоматически, если не заданы ни `--config`, ни `WL_CONFIG`; `panel-settings.json` и `wl-usage.json` управляются панелью.

## Push и приёмник

- **Только локальный режим (по умолчанию)** — `push_url` не задан, файлы остаются на машине. Редактируемая [вкладка «Белые списки»](https://github.com/Yar1klamer/3x-ui/blob/main/WL-TAB.md) панели может читать `wl_status.json` / `wl_remote_status.json` из каталога состояния; она пишет туда `checker_config.json`, который `wl-checker` загружает автоматически, если явная конфигурация не задана.
- **HTTP push** — `WL_PUSH_URL` + `WL_PUSH_TOKEN`; POST JSON `{source_host, links, status}` с Bearer-авторизацией; `--no-push` отключает отправку на один запуск.
- **SSH-приёмник (в комплекте)** — `receiver/wl-receive.py` проверяет присланные ссылки/метки (отклоняет запрещённые подстроки и значения скорости в метках) и атомарно пишет `wl_links.txt` и `wl_remote_status.json`; `receiver/aggregator.py` отдаёт подписку; `receiver/wl_freshness_probe.py` проверяет доставку и пишет `wl_freshness.json`. Старый поток описан в [docs/DEPLOY.md](docs/DEPLOY.md); развёртывание через systemd/Docker — в [docs/deployment.md](docs/deployment.md).

## Развёртывание

- **systemd**: установите пакет в venv, скопируйте `systemd/wl-checker.service` и `systemd/wl-checker.timer` (каждые 15 минут), включите таймер. Старые юниты (`wl-sub-*.service`) продолжают работать через шим совместимости `checker/checker.py`.
- **Docker**: `docker compose build && docker compose run --rm wl-checker run --verbose` — смонтируйте Xray и том состояния; образ работает под UID 10001.
- **CI**: `.github/workflows/ci.yml` запускает офлайн-тесты на Python 3.10–3.13, а также byte-compile и проверку синтаксиса shell.

## Безопасность и приватность

- В репозиторий не попадают приватные IP, имена хостов, UUID, токены и URL подписок. В примерах — только диапазоны RFC 5737 и фиктивные UUID.
- `print-config` скрывает `push_token`; конфиги должны быть доступны на чтение только пользователю сервиса.
- Push требует HTTPS (кроме loopback для локальных тестов). Приёмник отклоняет payload больше 3 МиБ, более 20 ссылок, управляющие символы и метки со значениями скорости.
- Чекер только читает публичные подписки и делает исходящие пробы; он не меняет настройки роутера, панели или прокси.
- Об уязвимостях сообщайте согласно [SECURITY.md](SECURITY.md).

## Ограничения

- Источники «белых списков» — сторонние, они могут меняться или исчезать; чекер использует кэш подписок как запасной вариант.
- Скорость и страна зависят от сетевого маршрута хоста; запускайте чекер там, где реально подключаются клиенты.
- Поддерживаются только ссылки `vless://`.
- Настройки порта/Reality/flow сохраняются в сгенерированной ссылке, но чекер не проверяет обход DPI и долгосрочную стабильность сверх проб 204/YouTube.
- Для реальных проверок нужен бинарник Xray; `--dry-run` без источников полезен только для CI и проверки конфигурации.

## Структура репозитория

```text
wl_checker/            модульный пакет (cli, config, pipeline, ranking, …)
checker/               шим совместимости + валидатор ссылок + скрипты SSH-push
receiver/              SSH-приёмник, агрегатор, freshness-probe
docs/                  архитектура, чекер, конфигурация, развёртывание, схемы
examples/              примеры ссылок, конфига и синтетические фикстуры
systemd/               старые юниты wl-sub-* + wl-checker.service/.timer
tests/                 офлайн-тесты (unittest/pytest)
scripts/               вспомогательные скрипты checksums
Dockerfile, docker-compose.yml, pyproject.toml
```

## Разработка

```bash
python3 -m pip install -e .
python3 -m unittest discover -s tests -v      # 29 офлайн-тестов
python3 -m pytest -q tests                    # необязательный запуск
python3 -m wl_checker --healthcheck
```

Тесты не делают реальных сетевых запросов. CI работает на Python 3.10–3.13.

## Частые вопросы

**Нужен ли root?** Нет, если `state_dir` и `/var/log/wl-checker` доступны на запись пользователю сервиса. Root нужен только для установки systemd-юнитов или записи в `/usr/local/bin`.

**Почему выбрано ноль ссылок?** Посмотрите счётчики в `wl_status.json`: `sources_fetched: 0` означает, что индекс/кэш недоступен; высокий `tcp_alive` при нулевом `xray_204_alive` обычно означает, что Xray отсутствует, отклонил конфиг или исходящий 443 заблокирован. Запустите с `--verbose`.

**Можно ли использовать другой список источников?** Да: `extra_sources` в конфиге или `WL_EXTRA_SOURCES="id=https://…"`. Источники должны отдавать обычные или Base64-строки `vless://`.

**Как сменить push-токен?** Измените `WL_PUSH_TOKEN` в окружении/секретном env-файле и перезапустите таймер; в репозитории ничего не хранится.

**Почему метки на русском?** `⚪ LTE · Белые списки N <flag>` — стабильный формат метки, который ожидают панель и приёмник; числа скорости в метки никогда не включаются.

## Лицензия

[MIT](LICENSE). См. [CHANGELOG.md](CHANGELOG.md) и [CONTRIBUTING.md](CONTRIBUTING.md).
