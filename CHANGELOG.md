# Changelog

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
