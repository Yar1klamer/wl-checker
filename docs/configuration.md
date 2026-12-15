# Configuration

`wl-checker` reads its configuration in three layers (later wins):

1. Built-in defaults (`wl_checker/config.py`).
2. Optional JSON or TOML file: `--config FILE`, then `WL_CONFIG`, otherwise `checker_config.json` from `state_dir` if it exists.
3. Environment variables with the `WL_` prefix.

Secrets belong in environment variables or a root-only env file, never in git. `wl-checker print-config` redacts `push_token`.

## Parameters

| Key | Env variable | Type | Default | Meaning |
|---|---|---|---|---|
| `state_dir` | `WL_STATE_DIR` | str | `/var/lib/wl-sub` | Directory for `wl_status.json`, `wl_links.txt`, caches, ranking history |
| `xray_bin` | `WL_XRAY_BIN` | str | `/usr/local/bin/xray` | Xray-core executable used for temporary SOCKS probes |
| `source_host` | `WL_SOURCE_HOST` | str | `wl-checker` | Checker name written into `wl_status.json` and pushed payloads |
| `min_speed_mbps` | `WL_MIN_SPEED_MBPS` | float | `10.0` | Minimum download speed to accept a candidate |
| `max_servers` | `WL_MAX_SERVERS` | int | `10` | Number of links in the final `wl_links.txt` |
| `max_204_test` | `WL_MAX_204_TEST` | int | `4000` | Cap of TCP-alive candidates sent to the HTTP-204 stage |
| `payload_bytes` | `WL_PAYLOAD_BYTES` | int | `2500000` | Speed-test download size (Cloudflare `__down`) |
| `pass_cache_ttl` | `WL_PASS_CACHE_TTL` | int | `1800` | Seconds a successful speed result stays trusted |
| `fail_cache_ttl` | `WL_FAIL_CACHE_TTL` | int | `3600` | Seconds a failed speed result is skipped |
| `max_fresh_cold` | — | int | `120` | Max fresh speed tests when cached pool is cold |
| `max_fresh_warm` | — | int | `80` | Max fresh speed tests when cached pool is warm |
| `target_alive_pool` | — | int | `25` | Cached-good size that switches cold to warm |
| `batch_size` | `WL_BATCH_SIZE` | int | `80` | Outbounds per temporary Xray instance |
| `probe_threads` | `WL_PROBE_THREADS` | int | `32` | Parallel curl probes in the HTTP-204 stage |
| `speed_threads` | `WL_SPEED_THREADS` | int | `10` | Parallel speed probes |
| `tcp_workers` | `WL_TCP_WORKERS` | int | `120` | Parallel TCP pre-check workers |
| `tcp_timeout` | `WL_TCP_TIMEOUT` | float | `1.3` | TCP connect timeout, seconds |
| `v2whitelist_url` | `WL_V2WHITELIST_URL` | str | public index URL | JSON index of public white-list subscriptions |
| `use_index` | `WL_USE_INDEX` | bool | `true` | Use the public whitelist index (`v2whitelist_url`) |
| `whitelist_source_ids` | `WL_WHITELIST_SOURCE_IDS` | list | `[]` | Restrict probing to these source IDs (comma-separated in env) |
| `extra_sources` | `WL_EXTRA_SOURCES` | list | bundled list | Extra `[id, [url, ...]]` sources; env format `id=url;id2=url2` |
| `priority_order` | — | list | bundled list | Order of source ids when probing candidates |
| `push_url` | `WL_PUSH_URL` | str/null | unset | Optional HTTP POST endpoint for the result payload |
| `push_token` | `WL_PUSH_TOKEN` | str/null | unset | Optional Bearer token for `push_url` |
| `push_timeout` | — | int | `15` | Push timeout in seconds |

When no explicit config is passed, `checker_config.json` from `state_dir` is used. The editable 3x-ui White Lists tab writes this file together with `panel-settings.json` and `wl-usage.json`.

## HTTP push adapter

Push is **disabled by default**: without `push_url` the checker only writes local state files. When configured, `wl-checker run` sends:

```json
{
  "source_host": "wl-checker",
  "links": "vless://…\n",
  "status": {"updated_at_utc": "…", "selected_count": 2, "checker_freshness": {"…": "…"}, "selected": ["…"]}
}
```

with `Authorization: Bearer <push_token>` and `Content-Type: application/json`. Only `https://` URLs are accepted, plus loopback `http://127.0.0.1` / `http://localhost` for local tests. `--no-push` skips the upload, `--dry-run` disables both state writes to the real directory and push.

The receiving side is up to you: an HTTP collector can validate the payload, or you can keep using the bundled SSH receiver (`receiver/wl-receive.py` + `checker/push.py`).

## Example config

See [`examples/config.example.toml`](../examples/config.example.toml). A minimal JSON config:

```json
{
  "state_dir": "/var/lib/wl-sub",
  "max_servers": 10,
  "min_speed_mbps": 10.0,
  "source_host": "my-checker"
}
```

## Validation and errors

- Unknown keys in a config file raise an error instead of being silently ignored.
- `WL_EXTRA_SOURCES` replaces the bundled extra list; use `extra_sources` in a config file for finer control.
- `push_url` without `https://` fails fast before any network request.
- `wl-checker healthcheck` checks Python version, `curl`, `xray_bin` executability and writability of `state_dir`.
