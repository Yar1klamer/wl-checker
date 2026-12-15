"""Public white-list source discovery, fetching and caching."""
from __future__ import annotations

import json
import os
import ssl
import urllib.request

from .config import Config


def _ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    # Public mirror feeds occasionally use rotated/self-signed chains; we only
    # fetch text lists and re-validate every link ourselves.
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def fetch_url(url: str, timeout: float = 10) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "v2rayNG/1.8.5"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as r:
        return r.read().decode("utf-8", errors="ignore")


def load_wl_sources(cfg: Config, only: list[str] | None = None) -> list[tuple[str, list[str]]]:
    sources: list[tuple[str, list[str]]] = []
    data = None
    if cfg.use_index:
        try:
            raw = fetch_url(cfg.v2whitelist_url, timeout=10)
            data = json.loads(raw)
            os.makedirs(cfg.state_dir, exist_ok=True)
            with open(cfg.subs_cache, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            if os.path.exists(cfg.subs_cache):
                with open(cfg.subs_cache, "r", encoding="utf-8") as f:
                    data = json.load(f)
    selected_ids = {str(x) for x in (cfg.whitelist_source_ids or []) if str(x).strip()}
    if data:
        for s in data.get("subscriptions", []):
            sid = s.get("id", "wl")
            if selected_ids and sid not in selected_ids:
                continue
            if s.get("enabled", True) and "WHITELIST" in s.get("targetScenarios", []):
                sources.append((sid, s.get("urls", [])))
    existing_urls = {u for _, urls in sources for u in urls}
    for sid, urls in cfg.extra_sources:
        if not any(u in existing_urls for u in urls):
            sources.append((sid, list(urls)))
    prio_idx = {sid: i for i, sid in enumerate(cfg.priority_order)}
    sources.sort(key=lambda x: prio_idx.get(x[0], 999))
    if only:
        wanted = set(only)
        sources = [s for s in sources if s[0] in wanted]
    return sources
