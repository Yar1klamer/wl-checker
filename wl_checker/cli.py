"""Command line interface for wl-checker."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from . import __version__
from .config import Config, load_config
from .pipeline import run_with_status
from .publish import push_http
from .validation import validate_files


def _health(cfg: Config) -> tuple[bool, dict]:
    checks = {}

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks[name] = {"ok": bool(ok)}
        if detail:
            checks[name]["detail"] = detail

    add("python", sys.version_info >= (3, 10), "%d.%d" % sys.version_info[:2])
    add("curl", bool(shutil.which("curl")), shutil.which("curl") or "not found")
    xray_ok = bool(cfg.xray_bin) and os.path.isfile(cfg.xray_bin) and os.access(cfg.xray_bin, os.X_OK)
    add("xray", xray_ok, cfg.xray_bin)
    state_ok = False
    detail = cfg.state_dir
    try:
        Path(cfg.state_dir).mkdir(parents=True, exist_ok=True)
        probe = Path(cfg.state_dir) / ".wl-checker-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        state_ok = True
    except Exception as exc:
        detail = f"{cfg.state_dir}: {exc}"
    add("state_dir", state_ok, detail)
    ok = all(item["ok"] for item in checks.values())
    return ok, {"ok": ok, "version": __version__, "checks": checks}


def _print_config(cfg: Config) -> None:
    print(json.dumps(cfg.public_dict(), ensure_ascii=False, indent=2, default=str))


def _run(args) -> int:
    cfg = load_config(args.config, overrides={"state_dir": args.output_dir} if args.output_dir else None)
    if args.dry_run:
        tmp = tempfile.mkdtemp(prefix="wl-checker-dry-run-")
        cfg = replace(cfg, state_dir=args.output_dir or tmp, push_url=None)
    try:
        count = run_with_status(cfg, only_sources=args.source, verbose=args.verbose, dry_run=args.dry_run)
        summary = {"ok": True, "dry_run": args.dry_run, "selected_count": count, "state_dir": cfg.state_dir}
        if not args.dry_run and not args.no_push and cfg.push_url:
            try:
                with open(cfg.out_txt, encoding="utf-8") as fh:
                    links = fh.read()
                with open(cfg.out_json, encoding="utf-8") as fh:
                    status = json.load(fh)
                summary["push"] = push_http({"source_host": cfg.source_host, "links": links, "status": status}, cfg)
            except Exception as exc:
                summary["push"] = {"enabled": True, "pushed": False, "error": str(exc)[:300]}
        if args.json or args.dry_run:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    finally:
        if args.dry_run and not args.output_dir:
            shutil.rmtree(cfg.state_dir, ignore_errors=True)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="wl-checker", description="White-list VLESS checker: collect, probe, rank, publish.")
    p.add_argument("--version", action="store_true", help="print version and exit")
    p.add_argument("--print-config", action="store_true", help="print effective config (secrets redacted) and exit")
    p.add_argument("--healthcheck", action="store_true", help="check python/curl/xray/state dir and exit")
    p.add_argument("--config", help="path to JSON/TOML config file")
    sub = p.add_subparsers(dest="command")

    r = sub.add_parser("run", help="run a full check cycle")
    r.add_argument("--config", dest="run_config", help="path to JSON/TOML config file")
    r.add_argument("--dry-run", action="store_true", help="do not modify state dir and do not push")
    r.add_argument("--once", action="store_true", help="accepted for compatibility; run exits after one cycle")
    r.add_argument("--source", action="append", default=None, help="only use this source id (repeatable)")
    r.add_argument("--output-dir", help="override state directory")
    r.add_argument("--verbose", "-v", action="store_true", help="print progress details")
    r.add_argument("--json", action="store_true", help="print machine-readable summary")
    r.add_argument("--no-push", action="store_true", help="skip HTTP push even if WL_PUSH_URL is set")
    r.add_argument("--version", action="store_true")

    h = sub.add_parser("healthcheck", help="verify runtime dependencies")
    h.add_argument("--config", dest="sub_config")

    pc = sub.add_parser("print-config", help="print effective config (secrets redacted)")
    pc.add_argument("--config", dest="sub_config")

    v = sub.add_parser("validate", help="validate wl_links.txt files (offline)")
    v.add_argument("files", nargs="+")
    v.add_argument("--forbid", action="append", default=[], help="forbidden substring (repeatable)")
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(argv)

    if getattr(args, "version", False):
        print(f"wl-checker {__version__}")
        return 0
    if args.command == "run":
        args.config = args.run_config or args.config
        return _run(args)
    if args.command == "healthcheck":
        cfg = load_config(args.sub_config or args.config)
        ok, report = _health(cfg)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if ok else 1
    if args.command == "print-config":
        _print_config(load_config(args.sub_config or args.config))
        return 0
    if args.command == "validate":
        ok, errors = validate_files(args.files, args.forbid)
        if ok:
            print("OK: links are valid")
            return 0
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    if args.print_config:
        _print_config(load_config(args.config))
        return 0
    if args.healthcheck:
        ok, report = _health(load_config(args.config))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if ok else 1
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
