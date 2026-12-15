"""Speed calculation and per-candidate probing via a local SOCKS port."""
from __future__ import annotations

from .network import curl_probe


def compute_mbps(size_bytes: int, total_time: float, ttfb: float, min_speed_mbps: float = 10.0) -> tuple[float, bool]:
    """Approximate transfer throughput excluding ~0.9*TTFB connection ramp-up."""
    if size_bytes < 250_000 or total_time <= 0.05:
        return 0.0, False
    xfer_time = max(total_time - 0.9 * ttfb, 0.2)
    mbps = (size_bytes * 8.0) / (xfer_time * 1_000_000.0)
    return round(mbps, 1), mbps >= min_speed_mbps


def probe_speed_candidate(cand: dict, port: int, cfg) -> tuple[bool, float, str, dict | None]:
    """Run download + YouTube + exit-country probes for one candidate.

    Returns (passed, speed_mbps, exit_iso, candidate_with_stats). Network
    failures are represented as a failed measurement, never an exception.
    """
    res = curl_probe(port, f"https://speed.cloudflare.com/__down?bytes={cfg.payload_bytes}", timeout=8)
    if not res or res[0] != 200:
        return False, 0.0, "", None
    spd, ok = compute_mbps(res[1], res[2], res[3], cfg.min_speed_mbps)
    if not ok:
        return False, spd, "", None
    yt = curl_probe(port, "https://www.youtube.com/generate_204", timeout=5)
    if not yt or yt[0] not in (200, 204):
        return False, spd, "", None
    iso = curl_probe(port, "https://ifconfig.co/country-iso", timeout=4, with_body=True)
    exit_iso = (iso or "").strip()[:2].upper() if iso and len(iso.strip()) == 2 else ""
    if exit_iso == "RU":
        ig = curl_probe(port, "https://www.instagram.com/", timeout=5, head_only=True)
        if not ig or ig[0] not in (200, 301, 302):
            return False, spd, exit_iso, None
    cand = dict(cand)
    cand["speed_mbps"] = spd
    cand["exit_iso"] = exit_iso
    cand["from_cache"] = False
    return True, spd, exit_iso, cand
