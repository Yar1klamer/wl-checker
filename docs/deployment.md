# Deployment

The checker needs Python 3.10+, `curl` and an Xray-core binary. It does not require root when `state_dir` is writable by its user and Xray is executable.

## Option A: systemd (recommended)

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

Adjust `ExecStart=/opt/wl-checker-venv/bin/wl-checker run --config /etc/wl-checker/config.toml --verbose` in the unit. Check:

```bash
systemctl list-timers wl-checker.timer
journalctl -u wl-checker.service -n 50 --no-pager
curl -fsS https://example.org >/dev/null # sanity: outbound network works
```

For optional HTTP push create `/etc/wl-checker/push.env` (`WL_PUSH_URL=…`, `WL_PUSH_TOKEN=…`), `chmod 600`, and add `EnvironmentFile=/etc/wl-checker/push.env` to the unit. Never commit that file.

The legacy SSH receiver can still be used: `checker/run.sh` invokes the compatibility shim and `checker/push.py`; install `receiver/wl-receive.py`, `receiver/aggregator.py` and `receiver/wl_freshness_probe.py` on the receiving host as described in [DEPLOY.md](DEPLOY.md).

## Option B: Docker

```bash
docker compose build
docker compose run --rm wl-checker --version
docker compose run --rm wl-checker run --dry-run --verbose
docker compose run --rm wl-checker run --verbose
```

The image does not bundle Xray: mount a compatible binary at `/usr/local/bin/xray`. State is stored in the `wl-state` volume. Provide `WL_PUSH_URL`/`WL_PUSH_TOKEN` via the environment or an untracked `.env` file. Run as the unprivileged `wlchecker` user (UID 10001).

## Option C: cron / one-shot

```bash
*/15 * * * * wlchecker /usr/local/bin/wl-checker run --config /etc/wl-checker/config.json >> /var/log/wl-checker/checker.log 2>&1
```

Use `flock` if runs may overlap:

```bash
flock -n /run/wl-checker.lock wl-checker run --config /etc/wl-checker/config.json
```

## Configuration and secrets

- Prefer environment variables for `WL_PUSH_TOKEN`; config files should be readable only by the service user.
- `state_dir` should be owned by the service user (`/var/lib/wl-sub` by default).
- Do not put subscription URLs containing credentials into the repository; use `WL_EXTRA_SOURCES` or the config file.
- `wl-checker healthcheck --config …` returns non-zero if any dependency is missing — use it as a pre-start check.

## Graceful shutdown and timeouts

`wl-checker run` handles `SIGTERM`/`SIGINT` between probes and cleans up temporary Xray processes and configs; systemd `TimeoutStartSec=1800` covers a full aggressive run. Temporary Xray configs live in `$TMPDIR` and are removed in `finally` blocks.

## Log rotation

Logs go to stdout/stderr; with systemd they are in the journal (`journalctl -u wl-checker`). The legacy unit appends to `/var/log/wl-checker/checker.log` — add a logrotate rule with `copytruncate` or switch to journal.

## Scaling

- One checker run is single-host; for more sources or faster cycles raise `tcp_workers`/`probe_threads` moderately, keep `batch_size` ≤120 for memory.
- Multiple checkers can feed the same collector if each has a unique `source_host`; rank history is local per state dir.
- Offline hosts: run with `--dry-run` and a cached `subscriptions_cache.json` to validate config without touching state.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `xray: not ok` in healthcheck | wrong `WL_XRAY_BIN` or not executable | install Xray-core or set path |
| `selected_count: 0` with `sources_fetched: 0` | source index unreachable and cache missing | check DNS/proxy, run with `-v` |
| all candidates fail `xray_204` | Xray config rejected or outbound blocked | run `xray run -test` manually, lower `batch_size` |
| push disabled | `WL_PUSH_URL` unset | set it or rely on local files |
| `state_dir` not writable | wrong permissions | `chown` state directory or change `WL_STATE_DIR` |
