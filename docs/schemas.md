# JSON-схемы и файлы состояния

Машиночитаемые схемы лежат в [`docs/schemas/`](schemas/) (JSON Schema draft 2020-12), синтетические примеры — в [`examples/fixtures/`](../examples/fixtures/). Все адреса в примерах — документационные диапазоны (RFC 5737), все UUID фиктивные.

| Файл | Схема | Кто создаёт | Назначение |
|---|---|---|---|
| `wl_status.json` | [`wl_status.schema.json`](schemas/wl_status.schema.json) | чекер (`pipeline.py`) | сводка последнего локального прогона, метаданные выбранных, все прошедшие кандидаты |
| `wl_remote_status.json` | [`wl_remote_status.schema.json`](schemas/wl_remote_status.schema.json) | приёмник | последний принятый push: число ссылок + встроенные status/freshness |
| `wl_freshness.json` | [`wl_freshness.schema.json`](schemas/wl_freshness.schema.json) | freshness-probe | состояние доставки (HTTPS-подписка, базовые профили, WL-ссылки) |
| `wl_links.txt` | [`wl_links.schema.json`](schemas/wl_links.schema.json) | чекер / приёмник | итоговые ссылки `vless://`, по одной в строке, нейтральные метки |
| `wl_checker_freshness.json` | inline-фрагмент `wl_freshness` | чекер | маркер последнего прогона (`started_at_utc`, `result`, `selected_count`, `elapsed_sec`) |
| `wl_rank_history.json` | внутренний | чекер | события надёжности по ключу sha256(профиль), окно 48 ч |
| `speed_cache.json` | внутренний | чекер | результат скорости по ключу: `passed`, `speed_mbps`, `exit_iso`, `tested_at` |

## `wl_status.json`

Обязательные: `updated_at_utc`, `source_host`, `selected_count`, `selected`. Ключевые поля:

- `run_mode`: `aggressive` или `dry-run`.
- `selected[]`: `index`, `label`, `source`, `host`, `port`, `net`, `sec`, `exit_iso`, `tcp_ms`, `ttfb_ms`, `speed_mbps`, `from_cache`, `orig_remark`, `uri`.
- `all_10mbps[]`: компактный список всех прошедших кандидатов (без полных URI).

Псевдонимы полей, встречающиеся в инструментах: `passed_speed_10mbps_yt` может трактоваться как `passed_speed`, `cached_reverified` — как число кэшированно-успешных; `source_host` может отображаться как имя чекера. Вкладка «Белые списки» читает файлы осторожно: отсутствующий файл или некорректный JSON дают пустое состояние, а не падение. Редактируемая вкладка также пишет `panel-settings.json`, `checker_config.json` и `wl-usage.json` в тот же каталог.

## `wl_remote_status.json`

Пишется приёмником после валидации. Обязательные: `received_at_utc`, `source_host`, `count` (0…20), `status`. `status` содержит присланный статус чекера и, если есть, `checker_freshness` той же формы, что `wl_checker_freshness.json`. `pushed_at_utc` необязателен.

## `wl_freshness.json`

- `home_last_seen`: последний маркер `checker_freshness`, переданный из remote-статуса, или `null`.
- `publication.result`: `ok`, `stale`, `unavailable` или `error`; необязательные `age_seconds`, `published_count`, `reason`.
- `client.result`: `ok`/`error`; необязательные `checked_at_utc`, `last_success_at_utc`, `wl_count`, `base_count`, `reason`.

## `wl_links.txt`

Один URI `vless://` на строку. Каждый fragment — URL-кодированная строка `⚪ LTE · Белые списки <N> <flag>`, где `<N>` от 1 до 20, а `<flag>` — пара региональных индикаторов или `🌐`. Значения скорости (`mbps`) в метках запрещены. Пустой файл допустим, если ни один кандидат не прошёл.

## Валидация

```bash
wl-checker validate /var/lib/wl-sub/wl_links.txt
python3 -m json.tool /var/lib/wl-sub/wl_status.json >/dev/null
```

Тесты репозитория разбирают каждую схему и фикстуру (`tests/test_package.py`). Для проверки экземпляров через `jsonschema` (необязательная зависимость):

```bash
python3 -m pip install jsonschema
python3 -c "import json,jsonschema; jsonschema.validate(json.load(open('examples/fixtures/wl_status.example.json')), json.load(open('docs/schemas/wl_status.schema.json')))"
```
