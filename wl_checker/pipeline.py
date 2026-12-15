"""End-to-end check pipeline: sources -> TCP -> Xray 204 -> speed -> rank -> publish."""
from __future__ import annotations

import concurrent.futures
import json
import os
import subprocess
import tempfile
import time

from .cache import load_speed_cache, save_speed_cache
from .config import Config
from .country import extract_flag, format_wl_uri
from .network import curl_probe, tcp_check
from .publish import publish_local
from .ranking import rank_candidates, read_json, update_history, write_json
from .sources import fetch_url, load_wl_sources
from .speed import probe_speed_candidate
from .uri import decode_sub_text, parse_vless
from .xray import build_xray_cfg, filter_valid_xray_cands


def _log(verbose: bool, *args) -> None:
    if verbose:
        print(*args, flush=True)


def _start_xray(cfg: Config, cands: list[dict], base_port: int):
    """Start a temporary Xray instance; returns (proc, cfg_path, valid_cands)."""
    valid = filter_valid_xray_cands(cands, base_port, cfg.xray_bin)
    if not valid:
        return None, None, []
    cfg_obj = build_xray_cfg(valid, base_port)
    tf = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    with tf:
        json.dump(cfg_obj, tf)
        cfg_path = tf.name
    proc = subprocess.Popen(
        [cfg.xray_bin, "run", "-c", cfg_path],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    time.sleep(0.8)
    if proc.poll() is not None:
        _stop_xray(proc, cfg_path)
        return None, None, []
    return proc, cfg_path, valid


def _stop_xray(proc, cfg_path: str | None) -> None:
    if proc is not None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
    if cfg_path and os.path.exists(cfg_path):
        os.unlink(cfg_path)


def run_check(cfg: Config, only_sources: list[str] | None = None, verbose: bool = True,
              dry_run: bool = False) -> int:
    """Execute one full check cycle and write state files. Returns selected count."""
    os.makedirs(cfg.state_dir, exist_ok=True)
    t_start = time.monotonic()
    now = time.time()
    sources = load_wl_sources(cfg, only=only_sources)
    speed_cache = load_speed_cache(cfg)
    observed: dict[str, bool] = {}
    previous_keys: list[str] = []
    try:
        with open(cfg.out_txt, encoding="utf-8") as previous:
            for line in previous:
                candidate = parse_vless(line)
                if candidate:
                    previous_keys.append(candidate["key_str"])
    except OSError:
        pass

    cands_map: dict[tuple, dict] = {}
    fetched_sources = []
    for sid, urls in sources:
        for u in urls:
            try:
                raw = fetch_url(u, timeout=8)
                cnt = 0
                for line in decode_sub_text(raw):
                    parsed = parse_vless(line)
                    if parsed:
                        k = parsed["key"]
                        if k not in cands_map:
                            parsed["source"] = sid
                            cands_map[k] = parsed
                            cnt += 1
                fetched_sources.append({"id": sid, "added": cnt})
                break
            except Exception:
                continue

    all_cands = list(cands_map.values())
    _log(verbose, f"[i] sources: {len(sources)}, unique candidates: {len(all_cands)}")

    # Step 1: fast parallel TCP pre-check (0 payload bytes)
    tcp_alive = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=cfg.tcp_workers) as ex:
        futs = {ex.submit(tcp_check, c, cfg.tcp_timeout): c for c in all_cands}
        for fut in concurrent.futures.as_completed(futs):
            if fut.result():
                tcp_alive.append(futs[fut])
            else:
                observed[futs[fut]["key_str"]] = False

    prio_idx = {sid: i for i, sid in enumerate(cfg.priority_order)}

    def _tcp_sort_key(x):
        ce = speed_cache.get(x["key_str"])
        cached_good = 0 if (ce and ce.get("passed") and (now - ce.get("tested_at", 0) < cfg.pass_cache_ttl)) else 1
        return (cached_good, prio_idx.get(x["source"], 999), x.get("tcp_ms", 9999))

    tcp_alive.sort(key=_tcp_sort_key)
    by_src: dict[str, list] = {}
    for x in tcp_alive:
        by_src.setdefault(x["source"], []).append(x)
    src_order = sorted(by_src.keys(), key=lambda s: prio_idx.get(s, 999))
    tcp_to_test = []
    pos = 0
    while len(tcp_to_test) < cfg.max_204_test:
        added_any = False
        for s in src_order:
            lst = by_src[s]
            if pos < len(lst):
                tcp_to_test.append(lst[pos])
                added_any = True
                if len(tcp_to_test) >= cfg.max_204_test:
                    break
        if not added_any:
            break
        pos += 1

    _log(verbose, f"[i] tcp alive: {len(tcp_alive)}, to 204-test: {len(tcp_to_test)}")

    # Step 2: HTTP 204 through temporary Xray SOCKS inbounds
    alive_204 = []
    base_port = 24100
    for i in range(0, len(tcp_to_test), cfg.batch_size):
        chunk = tcp_to_test[i:i + cfg.batch_size]
        proc, cfg_path, valid = _start_xray(cfg, chunk, base_port)
        if not valid:
            continue
        try:
            def _probe(item):
                idx, c = item
                res = curl_probe(base_port + idx, "https://cp.cloudflare.com/generate_204", timeout=6)
                if res and res[0] in (200, 204):
                    c["ttfb_ms"] = int(res[2] * 1000)
                    return c
                return None
            with concurrent.futures.ThreadPoolExecutor(max_workers=cfg.probe_threads) as ex:
                for candidate, res in zip(valid, ex.map(_probe, enumerate(valid))):
                    observed[candidate["key_str"]] = res is not None
                    if res:
                        alive_204.append(res)
        finally:
            _stop_xray(proc, cfg_path)
    _log(verbose, f"[i] xray 204 alive: {len(alive_204)}")

    # Step 3: cached-good light re-verify vs fresh speed measurement
    cached_verify = []
    fresh_cands = []
    for c in alive_204:
        ce = speed_cache.get(c["key_str"])
        if ce:
            age = now - ce.get("tested_at", 0)
            if ce.get("passed") and age < cfg.pass_cache_ttl:
                c["cached_speed"] = ce["speed_mbps"]
                c["cached_iso"] = ce.get("exit_iso", "")
                cached_verify.append(c)
                continue
            if (not ce.get("passed")) and age < cfg.fail_cache_ttl:
                continue
        fresh_cands.append(c)

    fresh_cands.sort(key=lambda x: (prio_idx.get(x["source"], 999), x.get("ttfb_ms", 9999)))
    max_fresh = cfg.max_fresh_warm if len(cached_verify) >= cfg.target_alive_pool else cfg.max_fresh_cold
    fresh_to_test = fresh_cands[:max_fresh]
    _log(verbose, f"[i] cached reverify: {len(cached_verify)}, fresh speed candidates: {len(fresh_to_test)}")

    tested_speed = []
    # 3A: lightweight YouTube 204 re-verify for cached-good servers
    if cached_verify:
        v_port = 24250
        for i in range(0, len(cached_verify), 40):
            batch = cached_verify[i:i + 40]
            cfg_obj = build_xray_cfg(batch, v_port)
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
                json.dump(cfg_obj, tf)
                cfg_path = tf.name
            proc = subprocess.Popen(
                [cfg.xray_bin, "run", "-c", cfg_path],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            try:
                time.sleep(0.8)
                if proc.poll() is not None:
                    continue

                def _reverify(item):
                    idx, c = item
                    p = v_port + idx
                    yt = curl_probe(p, "https://www.youtube.com/generate_204", timeout=5)
                    if not yt or yt[0] not in (200, 204):
                        return None
                    c["speed_mbps"] = c["cached_speed"]
                    c["exit_iso"] = c["cached_iso"]
                    c["from_cache"] = True
                    return c
                with concurrent.futures.ThreadPoolExecutor(max_workers=20) as ex:
                    for candidate, res in zip(batch, ex.map(_reverify, enumerate(batch))):
                        observed[candidate["key_str"]] = res is not None
                        if res:
                            tested_speed.append(res)
            finally:
                _stop_xray(proc, cfg_path)

    # 3B: fresh speed test for uncached candidates
    fresh_tested_cnt = 0
    if fresh_to_test:
        s_port = 24350
        cfg_obj = build_xray_cfg(fresh_to_test, s_port)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(cfg_obj, tf)
            cfg_path = tf.name
        proc = subprocess.Popen(
            [cfg.xray_bin, "run", "-c", cfg_path],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            time.sleep(0.8)
            speed_probe_started = proc.poll() is None

            def _speed(item):
                idx, c = item
                passed, spd, exit_iso, c_obj = probe_speed_candidate(c, s_port + idx, cfg)
                return (c["key_str"], passed, spd, exit_iso, c_obj)

            with concurrent.futures.ThreadPoolExecutor(max_workers=cfg.speed_threads) as ex:
                for kstr, passed, spd, iso, c_obj in ex.map(_speed, enumerate(fresh_to_test)):
                    fresh_tested_cnt += 1
                    if speed_probe_started:
                        observed[kstr] = passed
                    speed_cache[kstr] = {
                        "passed": passed,
                        "speed_mbps": spd,
                        "exit_iso": iso,
                        "tested_at": now,
                    }
                    if passed and c_obj:
                        tested_speed.append(c_obj)
        finally:
            _stop_xray(proc, cfg_path)

    save_speed_cache(cfg, speed_cache)
    history = update_history(read_json(cfg.rank_history), observed, now)
    write_json(cfg.rank_history, history)
    tested_speed = rank_candidates(
        tested_speed, history, previous_keys, speed_cache, now, cfg.pass_cache_ttl
    )

    # Pick up to max_servers with distinct hosts first
    selected = []
    seen_hosts = set()
    for c in tested_speed:
        if c["host"] in seen_hosts:
            continue
        selected.append(c)
        seen_hosts.add(c["host"])
        if len(selected) >= cfg.max_servers:
            break
    if len(selected) < cfg.max_servers:
        for c in tested_speed:
            if c not in selected:
                selected.append(c)
                if len(selected) >= cfg.max_servers:
                    break

    wl_lines = []
    selected_meta = []
    for i, c in enumerate(selected, 1):
        flag = extract_flag(c["remark"], c.get("exit_iso"))
        label = f"⚪ LTE · Белые списки {i} {flag}"
        final_uri = format_wl_uri(c["uri"], label)
        wl_lines.append(final_uri)
        selected_meta.append({
            "index": i,
            "label": label,
            "source": c["source"],
            "host": c["host"],
            "port": c["port"],
            "net": c["net"],
            "sec": c["sec"],
            "exit_iso": c.get("exit_iso", ""),
            "tcp_ms": c.get("tcp_ms"),
            "ttfb_ms": c.get("ttfb_ms"),
            "speed_mbps": c["speed_mbps"],
            "from_cache": c.get("from_cache", False),
            "orig_remark": c["remark"],
            "uri": final_uri,
        })

    status = {
        "updated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_host": cfg.source_host,
        "run_mode": "dry-run" if dry_run else "aggressive",
        "elapsed_sec": round(time.monotonic() - t_start, 1),
        "sources_fetched": len(fetched_sources),
        "total_unique": len(all_cands),
        "tcp_alive": len(tcp_alive),
        "xray_204_tested": len(tcp_to_test),
        "xray_204_alive": len(alive_204),
        "cached_reverified": len(cached_verify),
        "fresh_speed_tested": fresh_tested_cnt,
        "passed_speed_10mbps_yt": len(tested_speed),
        "selected_count": len(selected_meta),
        "selected": selected_meta,
        "all_10mbps": [
            {
                "source": c["source"],
                "host": c["host"],
                "exit_iso": c.get("exit_iso", ""),
                "speed_mbps": c["speed_mbps"],
                "ttfb_ms": c.get("ttfb_ms"),
                "from_cache": c.get("from_cache", False),
                "remark": c["remark"],
            }
            for c in tested_speed
        ],
    }
    publish_local(cfg, wl_lines, status)
    print(json.dumps({k: v for k, v in status.items() if k != "selected"}, ensure_ascii=False, indent=2))
    for m in selected_meta:
        print(f"SELECTED: {m['label']} | {m['source']} | {m['host']}:{m['port']} | exit={m['exit_iso']} | {m['speed_mbps']} Mbps | cached={m['from_cache']}")
    return len(selected_meta)


def run_with_status(cfg: Config, only_sources: list[str] | None = None,
                    verbose: bool = True, dry_run: bool = False) -> int:
    """Run a cycle and update the freshness marker (wl_checker_freshness.json)."""
    os.makedirs(cfg.state_dir, exist_ok=True)
    from .ranking import selection_status
    result = {"count": 0}

    def _run():
        result["count"] = run_check(cfg, only_sources, verbose, dry_run)
        return result["count"]

    selection_status(_run, cfg.freshness)
    return result["count"]
