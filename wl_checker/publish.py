"""Atomic local output and an optional configurable HTTP push adapter."""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

from .config import Config


def write_text_atomic(path: str, text: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def write_json_atomic(path: str, data) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def publish_local(cfg: Config, links: list[str], status: dict, preserve_existing: bool = True) -> None:
    if links or not preserve_existing or not os.path.exists(cfg.out_txt):
        write_text_atomic(cfg.out_txt, "\n".join(links) + ("\n" if links else ""))
    write_json_atomic(cfg.out_json, status)


def push_http(payload: dict, cfg: Config) -> dict:
    """POST JSON to cfg.push_url. Disabled unless WL_PUSH_URL is configured."""
    if not cfg.push_url:
        return {"enabled": False, "pushed": False, "reason": "WL_PUSH_URL is not configured"}
    if not cfg.push_url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise ValueError("WL_PUSH_URL must be https:// (or loopback http:// for local testing)")
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "wl-checker"}
    if cfg.push_token:
        headers["Authorization"] = f"Bearer {cfg.push_token}"
    req = urllib.request.Request(cfg.push_url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=cfg.push_timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            return {"enabled": True, "pushed": True, "status": resp.status, "response": raw[:2000]}
    except Exception as exc:
        return {"enabled": True, "pushed": False, "error": str(exc)[:500]}
