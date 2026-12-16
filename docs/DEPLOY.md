# Установка и эксплуатация

> Современное развёртывание (systemd-юниты/таймер, Docker, справочник по конфигурации): [deployment.md](deployment.md), [configuration.md](configuration.md), [checker.md](checker.md).

Ниже — типовая схема из двух машин: **чекер** (с xray) и **приёмник** (рядом с
3x-ui). Все пути и адреса — примеры; подставьте свои.

## 1. Приёмник

```bash
apt install -y python3 nginx        # + 3x-ui уже установлен
install -d -m 755 /opt/wl-sub /var/lib/wl-sub /var/log
install -m 755 receiver/wl-receive.py receiver/aggregator.py receiver/wl_freshness_probe.py /opt/wl-sub/
```

Создайте непривилегированного пользователя `wlrecv` с ключом и `authorized_keys`:

```
command="/usr/local/bin/wl-receive.py",no-port-forwarding,no-agent-forwarding,no-X11-forwarding,no-pty ssh-ed25519 AAAA... checker
```

(Файл `/usr/local/bin/wl-receive.py` — копия `receiver/wl-receive.py` с
`#!/usr/bin/env python3` и правом на запись в `WL_STATE_DIR`.)

Юниты:

```bash
install -m 644 systemd/wl-sub-aggregator.service systemd/wl-sub-freshness.* /etc/systemd/system/
# в wl-sub-freshness.service укажите WL_PROBE_HOST=your.panel.domain
systemctl daemon-reload
systemctl enable --now wl-sub-aggregator.service wl-sub-freshness.timer
```

Переменные для юнитов можно вынести в `EnvironmentFile=/etc/wl-sub.env`
(например, `WL_STATE_DIR`, `WL_XUI_DB`, `WL_PROBE_HOST`).

## 2. Чекер

```bash
install -d -m 755 /opt/wl-checker /var/log/wl-checker /var/lib/wl-sub
install -m 755 checker/checker.py checker/push.py checker/wl_ranking.py checker/run.sh /opt/wl-checker/
```

Конфигурация (пример `/etc/wl-checker.env`):

```ini
WL_STATE_DIR=/var/lib/wl-sub
WL_XRAY_BIN=/usr/local/bin/xray
WL_SOURCE_HOST=home-checker
WL_PUSH_TARGET=wlrecv@panel.example.com
WL_PUSH_KEY=/root/.ssh/id_ed25519_wlrecv
```

Проверьте, что xray установлен (`xray version`), а ключ добавлен в
`authorized_keys` приёмника как `wlrecv`.

Юниты:

```bash
install -m 644 systemd/wl-sub-checker.service systemd/wl-sub-checker.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now wl-sub-checker.timer
```

Ручной запуск: `systemctl start wl-sub-checker.service`, журнал —
`/var/log/wl-checker/checker.log` и `push.log`.

## 3. nginx и подписка

- 3x-ui слушает upstream (по умолчанию `127.0.0.1:45220`), `aggregator.py` —
  `127.0.0.1:45221`. В nginx проксируйте путь подписки на aggregator.
- Проверка: `curl -s http://127.0.0.1:45221/health` →
  `{"ok":true,"wl_count":N}`.

## 4. Проверка после установки

```bash
# 1) валидатор списка (на чекере или приёмнике)
python3 /opt/wl-checker/check_links.py /var/lib/wl-sub/wl_links.txt

# 2) свежесть публикации и HTTPS-доставки
cat /var/lib/wl-sub/wl_freshness.json
systemctl start wl-sub-freshness.service

# 3) тесты из репозитория
python3 -m unittest tests/test_public.py -v

# 4) контрольные суммы
bash scripts/verify-checksums.sh
```

## 5. Резервное копирование и откат

До изменений сохраните:

```bash
cp -a /var/lib/wl-sub /root/wl-sub-backup-$(date +%Y%m%d-%H%M%S)
cp -a /opt/wl-checker /root/wl-checker-backup-$(date +%Y%m%d-%H%M%S)     # на чекере
cp -a /opt/wl-sub /root/wl-sub-backup-$(date +%Y%m%d-%H%M%S)           # на приёмнике
```

Откат: остановите таймеры, верните каталоги из копии, затем
`systemctl daemon-reload` и запуск. `wl_links.txt` и `wl_remote_status.json`
атомарны — прерванная запись не оставляет полузаписанный файл.

## 6. Диагностика

| Симптом | Где смотреть |
|---|---|
| пустой/битый список | `/var/log/wl-checker/checker.log`, `wl_status.json` |
| пуш не проходит | `push.log`, `ssh -i KEY -v WL_PUSH_TARGET` |
| приёмник отклоняет | `/var/log/wl-receive.log` (REJECT: причина) |
| подписка без WL | `systemctl status wl-sub-aggregator`, `curl /health` |
| `freshness` = `stale` | `wl_checker_freshness.json`, таймер чекера, `wl_remote_status.json` |
| `probe_host_not_configured` | задайте `WL_PROBE_HOST` в юните probe |
