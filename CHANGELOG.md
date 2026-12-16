# История изменений

## Unreleased — интеграция с панелью 3x-ui

- `wl-checker` автоматически читает `checker_config.json` из `state_dir`, если не заданы `--config`/`WL_CONFIG`.
- Поддержаны `use_index`, `whitelist_source_ids` и `extra_sources` из настроек панели; источники фильтруются по ID.
- Офлайн-тесты: 29.

## 2.0.0 — модульный пакет, CLI, схемы, push-адаптер

- Монолитный чекер разбит на пакет `wl_checker` (config, sources, uri, network, xray, speed, cache, ranking, publish, validation, pipeline, cli).
- Новый CLI `wl-checker`: `run` (`--dry-run`, `--once`, `--source`, `--output-dir`, `--json`, `--no-push`), `print-config`, `healthcheck`, `validate`, `--version`.
- Конфигурация JSON/TOML + переопределения окружения `WL_*`; `push_token` скрывается в `print-config`.
- Необязательный HTTP push-адаптер (HTTPS/Bearer, loopback HTTP разрешён для тестов) — выключен по умолчанию.
- JSON-схемы для `wl_status.json`, `wl_remote_status.json`, `wl_freshness.json`, `wl_links.txt` и синтетические фикстуры.
- Юниты systemd, Dockerfile, docker-compose, CI GitHub Actions на Python 3.10–3.13.
- Набор офлайн-тестов расширен до 27 тестов.
- Старый `checker/checker.py` теперь шим совместимости, делегирующий пакету; `checker/run.sh` и SSH-приёмник продолжают работать.



## 2026-12-15 — первый публичный релиз

- `checker/checker.py` — версия с ранжированием по надёжности (окно 48 ч):
  сбор источников, TCP/204/скорость/стабильность через xray, запись
  `wl_links.txt` и `wl_status.json`.
- `checker/wl_ranking.py` — ограниченная история наблюдений, детерминированная
  сортировка, метка свежести `wl_checker_freshness.json`.
- `checker/push.py` — отправка по SSH через stdin, 3 попытки, проверка метки
  свежести перед отправкой; адрес и ключ задаются окружением.
- `checker/run.sh` — `flock` от параллельных прогонов, цепочка «чек → пуш».
- `checker/check_links.py` — новый валидатор и санитайзер `vless://` списков.
- `receiver/wl-receive.py` — приём и атомарная запись, перепроверка страны
  выхода через xray, защита от пустого/битого списка.
- `receiver/aggregator.py` — прокси подписки с добавлением WL-ссылок.
- `receiver/wl_freshness_probe.py` — контроль публикации и HTTPS-доставки.
- `systemd/` — юниты чекера, агрегатора и probe.
- `tests/test_public.py` — 9 офлайн-тестов.
- Документация: `README.md`, `ARCHITECTURE.md`, `DEPLOY.md`, `SANITIZATION.md`,
  `SECURITY.md`, `CONTRIBUTING.md`; санитизированы все инфраструктурные
  значения.
