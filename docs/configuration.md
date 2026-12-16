# Конфигурация

`wl-checker` читает конфигурацию в три слоя (последний побеждает):

1. Встроенные значения по умолчанию (`wl_checker/config.py`).
2. Необязательный файл JSON или TOML: `--config FILE`, затем `WL_CONFIG`, иначе `checker_config.json` из `state_dir`, если он существует.
3. Переменные окружения с префиксом `WL_`.

Секреты храните в переменных окружения или root-only env-файле, никогда в git. `wl-checker print-config` скрывает `push_token`.

## Параметры

| Ключ | Переменная | Тип | По умолчанию | Значение |
|---|---|---|---|---|
| `state_dir` | `WL_STATE_DIR` | str | `/var/lib/wl-sub` | Каталог для `wl_status.json`, `wl_links.txt`, кэшей и истории ранжирования |
| `xray_bin` | `WL_XRAY_BIN` | str | `/usr/local/bin/xray` | Исполняемый файл Xray-core для временных SOCKS-проб |
| `source_host` | `WL_SOURCE_HOST` | str | `wl-checker` | Имя чекера, записываемое в `wl_status.json` и push-payload |
| `min_speed_mbps` | `WL_MIN_SPEED_MBPS` | float | `10.0` | Минимальная скорость загрузки для принятия кандидата |
| `max_servers` | `WL_MAX_SERVERS` | int | `10` | Число ссылок в итоговом `wl_links.txt` |
| `max_204_test` | `WL_MAX_204_TEST` | int | `4000` | Лимит TCP-живых кандидатов, отправляемых на этап HTTP-204 |
| `payload_bytes` | `WL_PAYLOAD_BYTES` | int | `2500000` | Размер загрузки в тесте скорости (Cloudflare `__down`) |
| `pass_cache_ttl` | `WL_PASS_CACHE_TTL` | int | `1800` | Сколько секунд успешный результат скорости считается доверенным |
| `fail_cache_ttl` | `WL_FAIL_CACHE_TTL` | int | `3600` | Сколько секунд неудачный результат скорости пропускается |
| `max_fresh_cold` | — | int | `120` | Максимум свежих тестов скорости при холодном кэше |
| `max_fresh_warm` | — | int | `80` | Максимум свежих тестов скорости при тёплом кэше |
| `target_alive_pool` | — | int | `25` | Размер кэшированного пула, при котором холодный режим становится тёплым |
| `batch_size` | `WL_BATCH_SIZE` | int | `80` | Outbound-ов на временный экземпляр Xray |
| `probe_threads` | `WL_PROBE_THREADS` | int | `32` | Параллельных curl-проб на этапе HTTP-204 |
| `speed_threads` | `WL_SPEED_THREADS` | int | `10` | Параллельных проб скорости |
| `tcp_workers` | `WL_TCP_WORKERS` | int | `120` | Параллельных воркеров TCP-предпроверки |
| `tcp_timeout` | `WL_TCP_TIMEOUT` | float | `1.3` | Таймаут TCP-подключения, секунды |
| `v2whitelist_url` | `WL_V2WHITELIST_URL` | str | публичный URL индекса | JSON-индекс публичных подписок «белых списков» |
| `use_index` | `WL_USE_INDEX` | bool | `true` | Использовать публичный индекс (`v2whitelist_url`) |
| `whitelist_source_ids` | `WL_WHITELIST_SOURCE_IDS` | list | `[]` | Ограничить проверку этими ID источников (в env — через запятую) |
| `extra_sources` | `WL_EXTRA_SOURCES` | list | встроенный список | Доп. источники `[id, [url, ...]]`; формат env: `id=url;id2=url2` |
| `priority_order` | — | list | встроенный список | Порядок ID источников при проверке кандидатов |
| `push_url` | `WL_PUSH_URL` | str/null | не задан | Необязательный HTTP POST-эндпоинт для результата |
| `push_token` | `WL_PUSH_TOKEN` | str/null | не задан | Необязательный Bearer-токен для `push_url` |
| `push_timeout` | — | int | `15` | Таймаут push, секунды |

Если явная конфигурация не передана, используется `checker_config.json` из `state_dir`. Редактируемая вкладка «Белые списки» 3x-ui пишет этот файл вместе с `panel-settings.json` и `wl-usage.json`.

## HTTP push-адаптер

Push **выключен по умолчанию**: без `push_url` чекер пишет только локальные файлы состояния. Если он настроен, `wl-checker run` отправляет:

```json
{
  "source_host": "wl-checker",
  "links": "vless://…\n",
  "status": {"updated_at_utc": "…", "selected_count": 2, "checker_freshness": {"…": "…"}, "selected": ["…"]}
}
```

с `Authorization: Bearer <push_token>` и `Content-Type: application/json`. Принимаются только URL `https://`, плюс loopback `http://127.0.0.1` / `http://localhost` для локальных тестов. `--no-push` пропускает отправку, `--dry-run` отключает и запись состояния в реальный каталог, и push.

Приёмная сторона — на ваш выбор: HTTP-коллектор может проверять payload, либо можно продолжить использовать встроенный SSH-приёмник (`receiver/wl-receive.py` + `checker/push.py`).

## Пример конфигурации

См. [`examples/config.example.toml`](../examples/config.example.toml). Минимальный JSON-конфиг:

```json
{
  "state_dir": "/var/lib/wl-sub",
  "max_servers": 10,
  "min_speed_mbps": 10.0,
  "source_host": "my-checker"
}
```

## Валидация и ошибки

- Неизвестные ключи в файле конфигурации вызывают ошибку, а не игнорируются молча.
- `WL_EXTRA_SOURCES` заменяет встроенный список доп. источников; для более тонкого управления используйте `extra_sources` в файле конфигурации.
- `push_url` без `https://` сразу завершается ошибкой до любого сетевого запроса.
- `wl-checker healthcheck` проверяет версию Python, `curl`, исполняемость `xray_bin` и запись в `state_dir`.
