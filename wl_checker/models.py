"""Typed models shared by the WL checker pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ProbeSummary:
    sources_fetched: int = 0
    total_unique: int = 0
    tcp_alive: int = 0
    xray_204_tested: int = 0
    xray_204_alive: int = 0
    cached_reverified: int = 0
    fresh_speed_tested: int = 0
    passed_speed: int = 0
    selected_count: int = 0


@dataclass
class RunResult:
    status: dict[str, Any] = field(default_factory=dict)
    links: list[str] = field(default_factory=list)
    dry_run: bool = False
