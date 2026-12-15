# JSON schemas and state files

Machine-readable schemas live in [`docs/schemas/`](schemas/) (JSON Schema draft 2020-12) and synthetic examples in [`examples/fixtures/`](../examples/fixtures/). All addresses in examples are documentation ranges (RFC 5737), all UUIDs are fake.

| File | Schema | Producer | Purpose |
|---|---|---|---|
| `wl_status.json` | [`wl_status.schema.json`](schemas/wl_status.schema.json) | checker (`pipeline.py`) | last local run summary, selected metadata, all passing candidates |
| `wl_remote_status.json` | [`wl_remote_status.schema.json`](schemas/wl_remote_status.schema.json) | receiver | last accepted push: links count + embedded status/freshness |
| `wl_freshness.json` | [`wl_freshness.schema.json`](schemas/wl_freshness.schema.json) | freshness probe | delivery status (HTTPS subscription, base profiles, WL links) |
| `wl_links.txt` | [`wl_links.schema.json`](schemas/wl_links.schema.json) | checker / receiver | final `vless://` links, one per line, neutral labels |
| `wl_checker_freshness.json` | inline `wl_freshness` fragment | checker | last run marker (`started_at_utc`, `result`, `selected_count`, `elapsed_sec`) |
| `wl_rank_history.json` | internal | checker | reliability events keyed by sha256(profile key), bounded 48 h |
| `speed_cache.json` | internal | checker | per-key speed result, `passed`, `speed_mbps`, `exit_iso`, `tested_at` |

## `wl_status.json`

Required: `updated_at_utc`, `source_host`, `selected_count`, `selected`. Key fields:

- `run_mode`: `aggressive` or `dry-run`.
- `selected[]`: `index`, `label`, `source`, `host`, `port`, `net`, `sec`, `exit_iso`, `tcp_ms`, `ttfb_ms`, `speed_mbps`, `from_cache`, `orig_remark`, `uri`.
- `all_10mbps[]`: compact list of all passing candidates (no full URIs).

Field aliases seen in tooling: `passed_speed_10mbps_yt` may be treated as `passed_speed`, `cached_reverified` as cached-good count; `source_host` may be displayed as checker name. The panel’s White Lists tab reads the files defensively: a missing file or malformed JSON produces an empty state, never a crash. The editable panel tab also writes `panel-settings.json`, `checker_config.json` and `wl-usage.json` into the same directory.

## `wl_remote_status.json`

Written by the receiver after validation. Required: `received_at_utc`, `source_host`, `count` (0…20), `status`. `status` embeds the pushed checker status and, when present, `checker_freshness` with the same shape as `wl_checker_freshness.json`. `pushed_at_utc` is optional.

## `wl_freshness.json`

- `home_last_seen`: last `checker_freshness` marker relayed from the remote status, or `null`.
- `publication.result`: `ok`, `stale`, `unavailable` or `error`; optional `age_seconds`, `published_count`, `reason`.
- `client.result`: `ok`/`error`; optional `checked_at_utc`, `last_success_at_utc`, `wl_count`, `base_count`, `reason`.

## `wl_links.txt`

One `vless://` URI per line. Each fragment is URL-encoded `⚪ LTE · Белые списки <N> <flag>`, where `<N>` is 1…20 and `<flag>` is a regional-indicator pair or `🌐`. Speed values (`mbps`) are forbidden in labels. An empty file is valid when no candidates passed.

## Validation

```bash
wl-checker validate /var/lib/wl-sub/wl_links.txt
python3 -m json.tool /var/lib/wl-sub/wl_status.json >/dev/null
```

The repository tests parse every schema and fixture (`tests/test_package.py`). To validate instances with `jsonschema` (optional dependency):

```bash
python3 -m pip install jsonschema
python3 -c "import json,jsonschema; jsonschema.validate(json.load(open('examples/fixtures/wl_status.example.json')), json.load(open('docs/schemas/wl_status.schema.json')))"
```
