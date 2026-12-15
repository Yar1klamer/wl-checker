# How the checker works

## Lifecycle

```text
sources ──► normalize/dedup ──► TCP ──► Xray HTTP 204 ──► speed/YouTube/country ──► ranking ──► publish
```

1. **Sources** (`wl_checker/sources.py`). Fetches the public white-list index JSON, keeps entries where `enabled` is true and `targetScenarios` contains `WHITELIST`, merges bundled `extra_sources` and sorts by `priority_order`. The index is cached in `state_dir/subscriptions_cache.json`; if the network fails the cached copy is used. For each source the first reachable URL wins.
2. **Normalization** (`wl_checker/uri.py`). Subscription payloads may be plain text or Base64. Each `vless://` line is parsed: UUID, host, port, transport (`tcp`, `ws`, `grpc`, `xhttp`, `httpupgrade`), security (`none`, `tls`, `reality`), SNI/flow/ALPN/Reality keys. Private, loopback, link-local and documentation hosts are dropped; `encryption` other than `none` and post-quantum keys are dropped; `allowInsecure` is stripped. Duplicates are collapsed by connection tuple.
3. **TCP pre-check** (`wl_checker/network.py`). Parallel `socket.create_connection` with `tcp_timeout`; latency is stored in `tcp_ms`. Failed keys are recorded as `False` for reliability history.
4. **HTTP 204 via Xray** (`wl_checker/xray.py`, `pipeline.py`). Candidates are sorted (cached-good first, then source priority, then TCP latency) and capped by `max_204_test`. Each batch gets a temporary Xray config with one SOCKS inbound per candidate and a routing rule inbound→outbound. Xray config is checked with `xray run -test`; invalid configs are bisected so one bad outbound does not poison the batch. `curl --socks5-hostname` requests `https://cp.cloudflare.com/generate_204`; HTTP 200/204 marks the candidate alive and records TTFB.
5. **Speed and stability** (`wl_checker/speed.py`).
   - Cached-good candidates (younger than `pass_cache_ttl`) are re-verified with a ~2 KB YouTube 204 request and reuse the cached speed.
   - Failed results younger than `fail_cache_ttl` are skipped.
   - Fresh candidates download `payload_bytes` from `speed.cloudflare.com/__down`, require ≥250 KB, ≥`min_speed_mbps`, then YouTube 204, then exit country from `ifconfig.co/country-iso`. RU exits additionally require an Instagram HEAD response (200/301/302).
   - Throughput estimate excludes ~0.9×TTFB ramp-up and divides bytes×8 by transfer time.
6. **Ranking** (`wl_checker/ranking.py`). Reliability history keeps up to 12 observations per profile inside a 48-hour window and up to 4096 profiles. Score = `0.70·reliability + 0.15·speed + 0.10·(1−TTFB/2000ms) + 0.05·freshness`, quantized to `0.03` buckets; ties keep the previous order. Reliability starts at 0.75 prior `(3+successes)/(4+observations)`.
7. **Selection and labeling** (`wl_checker/pipeline.py`, `country.py`). Up to `max_servers` links with distinct hosts first; labels are `⚪ LTE · Белые списки N <flag>` and never contain speed values (the receiver rejects labels with `mbps`). The original fragment is replaced via URL-encoding.
8. **Publish** (`wl_checker/publish.py`). `wl_links.txt` is replaced atomically and left untouched if the new run selected zero links and the file already exists. `wl_status.json` is written atomically, `wl_rank_history.json` and `speed_cache.json` are updated, and `wl_checker_freshness.json` records run result (`ok`/`empty`/`error`). Optional HTTP push sends the links + status; `--dry-run` skips both real state writes and push.

## Cache and TTL

| File | TTL / retention |
|---|---|
| `speed_cache.json` | entries older than 12 h pruned; pass trusted `pass_cache_ttl`, fail skipped `fail_cache_ttl` |
| `wl_rank_history.json` | 48 h window, ≤12 events/profile, ≤4096 profiles |
| `subscriptions_cache.json` | overwritten on every successful index fetch; fallback only |

## Ranking stability

- Score buckets of 0.03 prevent noisy speed differences from reshuffling the list.
- Previous order is the tie-breaker, so an established list only changes when a candidate clearly wins.
- Close buckets keep the earlier candidate; there is intentionally no random shuffle.

## Extending

Add a source in `Config.extra_sources` (`[["id", ["https://…"]]]`) or via `WL_EXTRA_SOURCES="id=https://…"`. Add the id to `priority_order` to probe it earlier. Sources must return plain text or Base64 `vless://` lines.

## Debugging

```bash
wl-checker print-config
wl-checker healthcheck
wl-checker run --dry-run --source example_source --verbose
wl-checker validate /var/lib/wl-sub/wl_links.txt
```

- `--dry-run` uses a temporary state directory, does not touch the real one, and never pushes.
- Progress lines go to stdout (`[i] sources: …`), final status JSON and `SELECTED:` lines follow.
- Missing `xray` or no network yields zero selected links rather than a crash; `wl_checker_freshness.json` records `empty` or `error`.

## Resource notes

- Memory is bounded by `batch_size` temporary Xray outbounds (default 80); 640 MB is a safe systemd `MemoryMax`.
- `probe_threads`, `speed_threads` and `tcp_workers` control concurrency; lower them on small VPS/LXC hosts.
- Each speed test downloads up to `payload_bytes`; raise `min_speed_mbps` or lower `max_fresh_cold` on metered links.
