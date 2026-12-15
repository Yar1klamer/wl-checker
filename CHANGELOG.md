# Changelog

## Unreleased — интеграция с панелью 3x-ui

- `wl-checker` автоматически читает `checker_config.json` из `state_dir`, если не заданы `--config`/`WL_CONFIG`.
- Поддержаны `use_index`, `whitelist_source_ids` и `extra_sources` из настроек панели; источники фильтруются по ID.
- Офлайн-тесты: 29.

## 2.0.0 — modular package, CLI, schemas, push adapter

- Split the monolithic checker into the `wl_checker` package (config, sources, uri, network, xray, speed, cache, ranking, publish, validation, pipeline, cli).
- New `wl-checker` CLI: `run` (`--dry-run`, `--once`, `--source`, `--output-dir`, `--json`, `--no-push`), `print-config`, `healthcheck`, `validate`, `--version`.
- JSON/TOML config + `WL_*` environment overrides; `push_token` is redacted by `print-config`.
- Optional HTTP push adapter (HTTPS/Bearer, loopback HTTP allowed for tests) — disabled by default.
- JSON schemas for `wl_status.json`, `wl_remote_status.json`, `wl_freshness.json`, `wl_links.txt` and synthetic fixtures.
- systemd units, Dockerfile, docker-compose, GitHub Actions CI on Python 3.10–3.13.
- Offline test suite expanded to 27 tests.
- Legacy `checker/checker.py` is now a compatibility shim delegating to the package; `checker/run.sh` and SSH receiver keep working.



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
