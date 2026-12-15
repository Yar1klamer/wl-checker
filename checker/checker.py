#!/usr/bin/env python3
"""Compatibility shim for older systemd units.

The implementation lives in the modular `wl_checker` package:
    python3 -m wl_checker run --verbose
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wl_checker.config import load_config  # noqa: E402
from wl_checker.pipeline import run_with_status  # noqa: E402

if __name__ == "__main__":
    cfg = load_config()
    run_with_status(cfg, verbose=True, dry_run=False)
