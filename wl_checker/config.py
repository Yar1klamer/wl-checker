"""Configuration loading for wl-checker (defaults -> file -> environment)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Optional

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    tomllib = None

V2WHITELIST_SUBS_URL = 'https://raw.githubusercontent.com/NullCoreDeveloper/v2whitelist/master/subscriptions.json'
PRIORITY_ORDER = ['def_rkp_whitelist', 'def_vlessforu', 'def_kort_white', 'def_white_cidr_ru', 'pulseproxy_wl', 'igareck_checked', 'igareck_mob150', 'coloramamoe_sni', 'coloramamoe_wl', 'wlunlocker_all', 'void_bypass', 'byewhitelists2', 'aetris_wl_lite', 'flarefeed_ru', 'aviamasters_ru', 'rkpchannel_wl', 'def_scarlet_bs', 'def_pizduk_wl', 'def_airlink_whitelist', 'def_zieng_universal', 'zieng2_gh']
EXTRA_WL_SOURCES = [('pulseproxy_wl', ['https://raw.githubusercontent.com/pie-with-jam/PulseProxy/main/githubmirror/30.txt', 'https://raw.githubusercontent.com/pie-with-jam/PulseProxy/main/githubmirror/ru-whitelist.txt']), ('wlunlocker_all', ['https://raw.githubusercontent.com/wlunlocker/vpn-configs/main/whitelist_all.txt']), ('void_bypass', ['https://raw.githubusercontent.com/VOID-Anonymity/V.O.I.D-VPN_Bypass/main/url_work.txt']), ('byewhitelists2', ['https://raw.githubusercontent.com/ByeWhiteLists/ByeWhiteLists2/main/ByeWhiteLists2.txt']), ('coloramamoe_sni', ['https://raw.githubusercontent.com/coloramamoe/vless-parser/main/githubmirror/ru-sni-best-vless.txt']), ('coloramamoe_wl', ['https://raw.githubusercontent.com/coloramamoe/vless-parser/main/githubmirror/whitelist-vless.txt']), ('aetris_wl_lite', ['https://raw.githubusercontent.com/flaafix/AetrisVPN-white-list-lite/main/AetrisVPN.txt']), ('flarefeed_ru', ['https://vless.svinakraft.workers.dev/ru.txt']), ('igareck_checked', ['https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/WHITE-CIDR-RU-checked.txt']), ('igareck_mob150', ['https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/Vless-Reality-White-Lists-Rus-Mobile.txt']), ('aviamasters_ru', ['https://raw.githubusercontent.com/aviamastersgh/vpn-free-russia/main/ru_configs.txt']), ('rkpchannel_wl', ['https://raw.githubusercontent.com/RKPchannel/RKP_bypass_configs/main/whitelist.txt']), ('zieng2_gh', ['https://raw.githubusercontent.com/zieng2/wl/main/vless_universal.txt'])]


@dataclass
class Config:
    state_dir: str = "/var/lib/wl-sub"
    xray_bin: str = "/usr/local/bin/xray"
    source_host: str = "wl-checker"
    min_speed_mbps: float = 10.0
    max_servers: int = 10
    max_204_test: int = 4000
    payload_bytes: int = 2_500_000
    pass_cache_ttl: int = 30 * 60
    fail_cache_ttl: int = 60 * 60
    max_fresh_cold: int = 120
    max_fresh_warm: int = 80
    target_alive_pool: int = 25
    batch_size: int = 80
    probe_threads: int = 32
    speed_threads: int = 10
    tcp_workers: int = 120
    tcp_timeout: float = 1.3
    v2whitelist_url: str = V2WHITELIST_SUBS_URL
    extra_sources: list = field(default_factory=lambda: [tuple(x) for x in EXTRA_WL_SOURCES])
    priority_order: list = field(default_factory=lambda: list(PRIORITY_ORDER))
    push_url: Optional[str] = None
    push_token: Optional[str] = None
    push_timeout: int = 15
    use_index: bool = True
    whitelist_source_ids: list = field(default_factory=list)

    @property
    def out_txt(self) -> str: return os.path.join(self.state_dir, "wl_links.txt")
    @property
    def out_json(self) -> str: return os.path.join(self.state_dir, "wl_status.json")
    @property
    def subs_cache(self) -> str: return os.path.join(self.state_dir, "subscriptions_cache.json")
    @property
    def speed_cache(self) -> str: return os.path.join(self.state_dir, "speed_cache.json")
    @property
    def rank_history(self) -> str: return os.path.join(self.state_dir, "wl_rank_history.json")
    @property
    def freshness(self) -> str: return os.path.join(self.state_dir, "wl_checker_freshness.json")

    def public_dict(self) -> dict[str, Any]:
        """Config for --print-config; secrets are redacted."""
        data = {k: getattr(self, k) for k in self.__dataclass_fields__}
        if data.get("push_token"):
            data["push_token"] = "***"
        return data


_ENV_MAP = {
    "WL_STATE_DIR": ("state_dir", str),
    "WL_XRAY_BIN": ("xray_bin", str),
    "WL_SOURCE_HOST": ("source_host", str),
    "WL_MIN_SPEED_MBPS": ("min_speed_mbps", float),
    "WL_MAX_SERVERS": ("max_servers", int),
    "WL_MAX_204_TEST": ("max_204_test", int),
    "WL_PAYLOAD_BYTES": ("payload_bytes", int),
    "WL_PASS_CACHE_TTL": ("pass_cache_ttl", int),
    "WL_FAIL_CACHE_TTL": ("fail_cache_ttl", int),
    "WL_BATCH_SIZE": ("batch_size", int),
    "WL_PROBE_THREADS": ("probe_threads", int),
    "WL_SPEED_THREADS": ("speed_threads", int),
    "WL_TCP_WORKERS": ("tcp_workers", int),
    "WL_TCP_TIMEOUT": ("tcp_timeout", float),
    "WL_V2WHITELIST_URL": ("v2whitelist_url", str),
    "WL_PUSH_URL": ("push_url", str),
    "WL_PUSH_TOKEN": ("push_token", str),
}


def _parse_toml_fallback(raw: str) -> dict[str, Any]:
    """Minimal flat TOML parser for Python 3.10 (strings, numbers, booleans, JSON-compatible arrays)."""
    data: dict[str, Any] = {}
    for lineno, line in enumerate(raw.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        # strip trailing comments outside quotes
        in_str = False
        quote = ""
        escaped = False
        cut = len(stripped)
        for i, ch in enumerate(stripped):
            if escaped:
                escaped = False
                continue
            if ch == "\\" and in_str:
                escaped = True
                continue
            if in_str:
                if ch == quote:
                    in_str = False
                continue
            if ch in ("'", '"'):
                in_str = True
                quote = ch
            elif ch == "#":
                cut = i
                break
        stripped = stripped[:cut].strip()
        if not stripped:
            continue
        if stripped.startswith("["):
            raise ValueError("TOML tables are not supported on Python 3.10 (line %d)" % lineno)
        key, sep, val = stripped.partition("=")
        if not sep:
            raise ValueError("invalid TOML line %d" % lineno)
        key = key.strip()
        val = val.strip()
        try:
            data[key] = json.loads(val)
        except json.JSONDecodeError:
            low = val.lower()
            if low == "true":
                data[key] = True
            elif low == "false":
                data[key] = False
            else:
                try:
                    data[key] = int(val)
                except ValueError:
                    try:
                        data[key] = float(val)
                    except ValueError as exc:
                        raise ValueError("unsupported TOML value on line %d" % lineno) from exc
    return data


def _parse_toml(raw: str) -> dict[str, Any]:
    if tomllib is not None:
        return tomllib.loads(raw)
    return _parse_toml_fallback(raw)


def _load_file(path: str) -> dict[str, Any]:
    p = Path(path)
    raw = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".json":
        data = json.loads(raw)
    elif p.suffix.lower() in (".toml", ".tml"):
        data = _parse_toml(raw)
    else:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = _parse_toml(raw)
    if not isinstance(data, dict):
        raise ValueError("config root must be an object/table")
    return data


def load_config(path: Optional[str] = None, overrides: Optional[dict[str, Any]] = None) -> Config:
    cfg = Config()
    if not path:
        path = os.environ.get("WL_CONFIG") or None
    if not path:
        base = os.environ.get("WL_STATE_DIR") or cfg.state_dir
        candidate = os.path.join(base, "checker_config.json")
        if os.path.isfile(candidate):
            path = candidate
    if path:
        data = _load_file(path)
        if "extra_sources" in data:
            data["extra_sources"] = [tuple(x) for x in data["extra_sources"]]
        unknown = set(data) - set(cfg.__dataclass_fields__)
        if unknown:
            raise ValueError("unknown config keys: %s" % ", ".join(sorted(unknown)))
        cfg = replace(cfg, **data)
    for env_name, (attr, caster) in _ENV_MAP.items():
        if env_name in os.environ and os.environ[env_name] != "":
            cfg = replace(cfg, **{attr: caster(os.environ[env_name])})
    raw_use_index = os.environ.get("WL_USE_INDEX")
    if raw_use_index not in (None, ""):
        cfg = replace(cfg, use_index=raw_use_index.strip().lower() in ("1", "true", "yes", "on"))
    raw_ids = os.environ.get("WL_WHITELIST_SOURCE_IDS")
    if raw_ids:
        cfg = replace(
            cfg,
            whitelist_source_ids=[x.strip() for x in raw_ids.split(",") if x.strip()],
        )
    extra_env = os.environ.get("WL_EXTRA_SOURCES")
    if extra_env:
        pairs = []
        for item in extra_env.split(";"):
            if not item.strip():
                continue
            sid, sep, url = item.partition("=")
            if sep and sid.strip() and url.strip():
                pairs.append((sid.strip(), [url.strip()]))
        cfg = replace(cfg, extra_sources=pairs)
    if overrides:
        clean = {k: v for k, v in overrides.items() if v is not None}
        cfg = replace(cfg, **clean)
    return cfg
