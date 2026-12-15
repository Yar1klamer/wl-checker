# wl-checker

[![CI](https://github.com/Yar1klamer/wl-checker/actions/workflows/ci.yml/badge.svg)](https://github.com/Yar1klamer/wl-checker/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB)

**Self-hosted white-list VLESS checker.** It collects public whitelist subscriptions, checks which servers actually work, measures speed and stability, keeps a small ranked list fresh, and publishes it as plain links plus JSON telemetry. It also includes an optional SSH receiver/aggregator for running the checker on one machine (home network or mobile link) while another machine serves the result.

**Companion repositories:** [Yar1klamer/3x-ui](https://github.com/Yar1klamer/3x-ui) — unified fork of 3x-ui with the editable White Lists tab (checker sources/settings, per-user WL, priority presets, usage tracking), and [Yar1klamer/3xui-cascade](https://github.com/Yar1klamer/3xui-cascade) — deployment scripts for 3x-ui + Xray.

> **RU кратко:** автономный чекер «белых списков» для VLESS: собирает публичные подписки, проверяет TCP → HTTP 204 через Xray → скорость/YouTube/страну выхода, ранжирует с историей надёжности и публикует `wl_links.txt` + `wl_status.json`. Есть необязательный HTTP-push, Docker, systemd и SSH-приёмник. В публичных примерах — только синтетика (RFC 5737, фиктивные UUID).

---

## Features

- **Modular Python package** (`wl_checker/`): config, sources, URI parsing, network, Xray, speed, cache, ranking, publish, pipeline, CLI.
- **Honest measurements**: TCP pre-check → Xray `generate_204` → Cloudflare download ≥ 10 Mbit/s → YouTube 204 → exit country; RU exit needs Instagram reachability.
- **Bounded state**: TTL speed cache, 48-hour reliability history (≤12 events per profile), atomic writes.
- **Stable ranking**: reliability dominates, scores are bucketed, previous order is the tie-breaker.
- **CLI**: `wl-checker run`, `--dry-run`, `--once`, `--source`, `--config`, `--verbose`, `--json`, `print-config`, `validate`, `healthcheck`, `--version`.
- **Config**: JSON or TOML + `WL_*` environment overrides; secrets are redacted from `print-config`.
- **Optional push adapter**: disabled unless `WL_PUSH_URL` is set; HTTPS + Bearer token; loopback HTTP allowed for tests.
- **Deployment**: systemd service/timer, Dockerfile + compose, CI (Python 3.10–3.13), 29 offline tests.
- **Formats**: JSON schemas in [`docs/schemas/`](docs/schemas/) and synthetic fixtures in [`examples/fixtures/`](examples/fixtures/).
- **No third-party runtime dependencies** — Python standard library, `curl`, Xray-core.

## How it works

```text
 public WL index ─┐
 extra_sources ───┴─► fetch & dedup ─► TCP check ─► Xray HTTP 204 ─► speed + YouTube + country
                                                                          │
        wl_links.txt ◄─ labels ◄─ select top N ◄─ ranking ◄─ reliability history / TTL cache
        wl_status.json
        optional HTTPS push ─► collector / SSH receiver ─► wl_remote_status.json
```

Details: [architecture](docs/ARCHITECTURE.md) · [checker pipeline](docs/checker.md) · [configuration](docs/configuration.md) · [deployment](docs/deployment.md) · [schemas](docs/schemas.md).

## Quick start

```bash
git clone https://github.com/Yar1klamer/wl-checker.git
cd wl-checker
python3 -m pip install -e .          # installs the `wl-checker` command

wl-checker --version
wl-checker --print-config
wl-checker validate examples/wl_links.example.txt

# safe test: temporary state directory, no push
wl-checker run --dry-run --verbose

# real run
sudo mkdir -p /var/lib/wl-sub && sudo chown "$USER" /var/lib/wl-sub
wl-checker run --verbose
```

Requirements: Python ≥ 3.10, `curl`, Xray-core binary at `/usr/local/bin/xray` (override with `--config`/`WL_XRAY_BIN`). `wl-checker healthcheck` reports missing pieces.

### CLI reference

```text
wl-checker run [--once] [--dry-run] [--source ID]... [--output-dir DIR]
               [--config FILE] [--verbose] [--json] [--no-push]
wl-checker print-config [--config FILE]
wl-checker healthcheck  [--config FILE]
wl-checker validate FILE... [--forbid SUBSTRING]
wl-checker --version | --print-config | --healthcheck | --help
```

Exit codes: `0` success, `1` validation/health failure or runtime error, `2` usage error.

## Output files

Default directory: `/var/lib/wl-sub` (set `state_dir` / `WL_STATE_DIR`).

| File | What it contains |
|---|---|
| `wl_links.txt` | up to `max_servers` `vless://` links, label `⚪ LTE · Белые списки N <flag>`; kept unchanged when a run finds zero servers |
| `wl_status.json` | run summary, selected metadata, all candidates passing speed checks |
| `wl_checker_freshness.json` | last run marker: timestamps, `result`, `selected_count` |
| `wl_rank_history.json` | bounded reliability events (internal) |
| `speed_cache.json` | speed results with TTLs (internal) |
| `subscriptions_cache.json` | last successfully fetched public index |
| `wl_remote_status.json` | written by the receiver, not the checker |
| `checker_config.json` | optional config written by the 3x-ui WL tab; loaded automatically when no explicit `--config`/`WL_CONFIG` is set |

`panel-settings.json` and `wl-usage.json` are also written by the panel in the same directory and are not produced by the checker.

Schemas: [docs/schemas.md](docs/schemas.md).

## Configuration

Minimal `config.toml`:

```toml
state_dir = "/var/lib/wl-sub"
xray_bin = "/usr/local/bin/xray"
source_host = "my-checker"
min_speed_mbps = 10.0
max_servers = 10
# push_url = "https://collector.example.org/wl/push"
# push_token = "prefer WL_PUSH_TOKEN env instead"
```

Every key can be set through `WL_*` env vars (`WL_STATE_DIR`, `WL_XRAY_BIN`, `WL_MIN_SPEED_MBPS`, `WL_MAX_SERVERS`, `WL_PUSH_URL`, `WL_PUSH_TOKEN`, …). Full table: [docs/configuration.md](docs/configuration.md); example: [`examples/config.example.toml`](examples/config.example.toml).

When the 3x-ui panel uses this checker, its editable [White Lists tab](https://github.com/Yar1klamer/3x-ui/blob/main/WL-TAB.md) writes `checker_config.json` into the state directory. `wl-checker` loads it automatically when neither `--config` nor `WL_CONFIG` is set; `panel-settings.json` and `wl-usage.json` are managed by the panel.

## Push and receiver

- **Local-only mode (default)** — no `push_url`, files stay on the machine. The panel’s editable [White Lists tab](https://github.com/Yar1klamer/3x-ui/blob/main/WL-TAB.md) can read `wl_status.json` / `wl_remote_status.json` from the state directory; it writes `checker_config.json` there, which `wl-checker` loads automatically when no explicit config is given.
- **HTTP push** — `WL_PUSH_URL` + `WL_PUSH_TOKEN`; POST JSON `{source_host, links, status}` with Bearer auth; `--no-push` disables it for one run.
- **SSH receiver (bundled)** — `receiver/wl-receive.py` validates pushed links/labels (rejects forbidden substrings and speed values in labels), atomically writes `wl_links.txt` and `wl_remote_status.json`; `receiver/aggregator.py` renders the subscription; `receiver/wl_freshness_probe.py` checks delivery and writes `wl_freshness.json`. Legacy flow is documented in [docs/DEPLOY.md](docs/DEPLOY.md); deployment with systemd/Docker is in [docs/deployment.md](docs/deployment.md).

## Deployment

- **systemd**: install package in a venv, copy `systemd/wl-checker.service` and `systemd/wl-checker.timer` (every 15 minutes), enable the timer. Legacy units (`wl-sub-*.service`) still work through the `checker/checker.py` compatibility shim.
- **Docker**: `docker compose build && docker compose run --rm wl-checker run --verbose` — mount Xray and a state volume; the image runs as UID 10001.
- **CI**: `.github/workflows/ci.yml` runs offline tests on Python 3.10–3.13 plus byte-compile and shell syntax checks.

## Security and privacy

- No private IPs, hostnames, UUIDs, tokens or subscription URLs are committed. Examples use RFC 5737 documentation ranges and fake UUIDs.
- `print-config` redacts `push_token`; config files should be readable only by the service user.
- Push requires HTTPS (except loopback for local tests). Receiver rejects payloads over 3 MiB, more than 20 links, control characters and labels with speed values.
- The checker only reads public subscriptions and makes outbound probes; it does not modify router, panel or proxy configuration.
- Report vulnerabilities as described in [SECURITY.md](SECURITY.md).

## Limitations

- White-list sources are third-party and may change or disappear; the checker falls back to cached subscriptions.
- Speed and country results depend on the host’s network path; run the checker where clients actually connect.
- Only `vless://` links are supported.
- Port/Reality/flow preferences are preserved in the generated link, but the checker does not verify DPI bypass or long-term stability beyond the 204/YouTube probes.
- An Xray binary is required for real checks; `--dry-run` with no sources is useful for CI/config validation only.

## Repository layout

```text
wl_checker/            modular package (cli, config, pipeline, ranking, …)
checker/               legacy shim + link validator + SSH push scripts
receiver/              SSH receiver, aggregator, freshness probe
docs/                  architecture, checker, configuration, deployment, schemas
examples/              example links, config, synthetic fixtures
systemd/               legacy wl-sub-* units + wl-checker.service/.timer
tests/                 offline tests (unittest/pytest)
scripts/               checksum helpers
Dockerfile, docker-compose.yml, pyproject.toml
```

## Development

```bash
python3 -m pip install -e .
python3 -m unittest discover -s tests -v      # 29 offline tests
python3 -m pytest -q tests                    # optional runner
python3 -m wl_checker --healthcheck
```

No live network calls are made by the tests. CI runs on Python 3.10–3.13.

## FAQ

**Does it need root?** No, if `state_dir` and `/var/log/wl-checker` are writable by the service user. Root is only needed to install systemd units or write to `/usr/local/bin`.

**Why are there zero selected links?** Check `wl_status.json` counters: `sources_fetched: 0` means the index/cache is unavailable; high `tcp_alive` but zero `xray_204_alive` usually means Xray is missing, rejected the config or outbound 443 is blocked. Run with `--verbose`.

**Can I use a different list of sources?** Yes: `extra_sources` in config or `WL_EXTRA_SOURCES="id=https://…"`. Sources must return plain or Base64 `vless://` lines.

**How do I rotate the push token?** Change `WL_PUSH_TOKEN` in the environment/secret env file and restart the timer unit; nothing is stored in the repository.

**Why are labels in Russian?** `⚪ LTE · Белые списки N <flag>` is the stable label format expected by the panel and receiver; labels never include speed numbers.

## License

[MIT](LICENSE). See [CHANGELOG.md](CHANGELOG.md) and [CONTRIBUTING.md](CONTRIBUTING.md).
