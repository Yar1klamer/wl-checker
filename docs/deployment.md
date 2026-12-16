# Развёртывание

Чекеру нужны Python 3.10+, `curl` и бинарник Xray-core. Root не требуется, если `state_dir` доступен на запись пользователю сервиса, а Xray исполняем.

## Вариант A: systemd (рекомендуется)

```bash
sudo useradd --system --home-dir /var/lib/wl-sub --shell /usr/sbin/nologin wlchecker
sudo python3 -m venv /opt/wl-checker-venv
sudo /opt/wl-checker-venv/bin/pip install /opt/wl-checker
sudo mkdir -p /var/lib/wl-sub /var/log/wl-checker /etc/wl-checker
sudo chown wlchecker:wlchecker /var/lib/wl-sub /var/log/wl-checker
sudo cp examples/config.example.toml /etc/wl-checker/config.toml
sudo install -m 0644 systemd/wl-checker.service /etc/systemd/system/
sudo install -m 0644 systemd/wl-checker.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now wl-checker.timer
```

Поправьте в юните `ExecStart=/opt/wl-checker-venv/bin/wl-checker run --config /etc/wl-checker/config.toml --verbose`. Проверьте:

```bash
systemctl list-timers wl-checker.timer
journalctl -u wl-checker.service -n 50 --no-pager
curl -fsS https://example.org >/dev/null # проверка: исходящая сеть работает
```

Для необязательного HTTP push создайте `/etc/wl-checker/push.env` (`WL_PUSH_URL=…`, `WL_PUSH_TOKEN=…`), `chmod 600` и добавьте `EnvironmentFile=/etc/wl-checker/push.env` в юнит. Никогда не коммитьте этот файл.

Старый SSH-приёмник всё ещё можно использовать: `checker/run.sh` вызывает шим совместимости и `checker/push.py`; установите `receiver/wl-receive.py`, `receiver/aggregator.py` и `receiver/wl_freshness_probe.py` на принимающий хост, как описано в [DEPLOY.md](DEPLOY.md).

## Вариант B: Docker

```bash
docker compose build
docker compose run --rm wl-checker --version
docker compose run --rm wl-checker run --dry-run --verbose
docker compose run --rm wl-checker run --verbose
```

Образ не содержит Xray: смонтируйте совместимый бинарник в `/usr/local/bin/xray`. Состояние хранится в томе `wl-state`. Передайте `WL_PUSH_URL`/`WL_PUSH_TOKEN` через окружение или неотслеживаемый `.env`. Запуск идёт от непривилегированного пользователя `wlchecker` (UID 10001).

## Вариант C: cron / одноразовый запуск

```bash
*/15 * * * * wlchecker /usr/local/bin/wl-checker run --config /etc/wl-checker/config.json >> /var/log/wl-checker/checker.log 2>&1
```

Если запуски могут пересекаться, используйте `flock`:

```bash
flock -n /run/wl-checker.lock wl-checker run --config /etc/wl-checker/config.json
```

## Конфигурация и секреты

- Для `WL_PUSH_TOKEN` предпочтительны переменные окружения; файлы конфигурации должны быть доступны на чтение только пользователю сервиса.
- `state_dir` должен принадлежать пользователю сервиса (`/var/lib/wl-sub` по умолчанию).
- Не кладите в репозиторий URL подписок с учётными данными; используйте `WL_EXTRA_SOURCES` или файл конфигурации.
- `wl-checker healthcheck --config …` возвращает ненулевой код при отсутствии зависимости — используйте его как предстартовую проверку.

## Корректное завершение и таймауты

`wl-checker run` обрабатывает `SIGTERM`/`SIGINT` между пробами и удаляет временные процессы и конфиги Xray; systemd `TimeoutStartSec=1800` покрывает полный агрессивный запуск. Временные конфиги Xray лежат в `$TMPDIR` и удаляются в блоках `finally`.

## Ротация логов

Логи идут в stdout/stderr; с systemd они попадают в journal (`journalctl -u wl-checker`). Старый юнит дописывает `/var/log/wl-checker/checker.log` — добавьте правило logrotate с `copytruncate` или перейдите на journal.

## Масштабирование

- Один запуск чекера — один хост; для большего числа источников или более частых циклов умеренно повышайте `tcp_workers`/`probe_threads`, держите `batch_size` ≤120 ради памяти.
- Несколько чекеров могут отправлять результаты одному коллектору, если у каждого уникальный `source_host`; история ранжирования локальна для каждого state-каталога.
- Для офлайн-хостов: запускайте с `--dry-run` и кэшированным `subscriptions_cache.json`, чтобы проверить конфиг, не трогая состояние.

## Диагностика

| Симптом | Вероятная причина | Решение |
|---|---|---|
| `xray: not ok` в healthcheck | неверный `WL_XRAY_BIN` или нет прав на запуск | установите Xray-core или укажите путь |
| `selected_count: 0` при `sources_fetched: 0` | индекс источников недоступен, кэша нет | проверьте DNS/прокси, запустите с `-v` |
| все кандидаты проваливают `xray_204` | конфиг Xray отклонён или исходящий трафик заблокирован | вручную запустите `xray run -test`, уменьшите `batch_size` |
| push выключен | `WL_PUSH_URL` не задан | задайте его или используйте локальные файлы |
| `state_dir` недоступен на запись | неверные права | выполните `chown` для каталога или смените `WL_STATE_DIR` |
