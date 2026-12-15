"""Bounded reliability history and one status marker per home checker run."""

import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import time


HISTORY_SECONDS = 48 * 3600
MAX_OBSERVATIONS = 12
MAX_PROFILES = 4096
SCORE_BUCKET = 0.03


def profile_id(key):
    return hashlib.sha256(key.encode()).hexdigest()


def read_json(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def write_json(path, data):
    path = Path(path)
    out = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    tmp = Path(out.name)
    try:
        with out:
            json.dump(data, out, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def update_history(history, observed, now):
    result = {}
    for key, events in history.items():
        if not isinstance(events, list):
            continue
        fresh = [
            event for event in events
            if isinstance(event, list) and len(event) == 2
            and isinstance(event[0], (float, int))
            and type(event[1]) is bool
            and now - HISTORY_SECONDS <= event[0] <= now
        ]
        if fresh:
            result[key] = sorted(fresh, key=lambda event: event[0])[-MAX_OBSERVATIONS:]
    for key, passed in observed.items():
        events = result.setdefault(profile_id(key), [])
        if events and events[-1][0] == now:
            events[-1] = [now, passed]
        else:
            events.append([now, passed])
        del events[:-MAX_OBSERVATIONS]
    latest = sorted(result, key=lambda key: (-result[key][-1][0], key))[:MAX_PROFILES]
    return {key: result[key] for key in latest}


def rank_candidates(candidates, history, previous_keys, speed_cache, now, speed_ttl):
    previous = {key: index for index, key in enumerate(previous_keys)}

    def sort_key(candidate):
        key = candidate["key_str"]
        hashed = profile_id(key)
        events = history.get(hashed, [])
        reliability = (3 + sum(event[1] for event in events)) / (4 + len(events))
        mbps = max(10, candidate["speed_mbps"])
        speed = min(1.0, math.log10(mbps / 10))
        delay = 1 - min(1.0, max(0, candidate.get("ttfb_ms") or 2000) / 2000)
        measured = speed_cache.get(key, {}).get("tested_at", now)
        freshness = 1 - min(1.0, max(0, now - measured) / speed_ttl)
        score = 0.70 * reliability + 0.15 * speed + 0.10 * delay + 0.05 * freshness
        return (-int(score / SCORE_BUCKET), previous.get(key, len(previous)), -score, hashed)

    return sorted(candidates, key=sort_key)


def utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def selection_status(run_check, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    previous = read_json(path)
    started_at = utc_now()
    start = time.monotonic()

    def save(result, count):
        completed_at = utc_now()
        write_json(path, {
            "started_at_utc": started_at,
            "completed_at_utc": completed_at,
            "last_success_at_utc": completed_at if result == "ok" else previous.get("last_success_at_utc"),
            "result": result,
            "selected_count": count,
            "elapsed_sec": round(time.monotonic() - start, 1),
        })

    try:
        count = run_check()
    except Exception:
        save("error", 0)
        raise
    save("ok" if count else "empty", count)
