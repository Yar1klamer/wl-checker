"""Persistent speed-measurement cache."""
from __future__ import annotations

import json
import os
import time

from .config import Config


def load_speed_cache(cfg: Config) -> dict:
    now = time.time()
    if not os.path.exists(cfg.speed_cache):
        return {}
    try:
        with open(cfg.speed_cache, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return {k: v for k, v in raw.items() if now - v.get("tested_at", 0) < 12 * 3600}
    except Exception:
        return {}


def save_speed_cache(cfg: Config, cache: dict) -> None:
    os.makedirs(cfg.state_dir, exist_ok=True)
    tmp = cfg.speed_cache + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)
    os.replace(tmp, cfg.speed_cache)
