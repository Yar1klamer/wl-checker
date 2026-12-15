#!/usr/bin/env python3
"""Offline tests for the modular wl_checker package and CLI."""
from __future__ import annotations

import base64
import http.server
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from wl_checker import __version__
from wl_checker.cache import load_speed_cache, save_speed_cache
from wl_checker.cli import main as cli_main
from wl_checker.config import Config, load_config
from wl_checker.pipeline import run_check, run_with_status
from wl_checker.publish import push_http, write_json_atomic, write_text_atomic
from wl_checker.ranking import profile_id, rank_candidates, update_history
from wl_checker.speed import compute_mbps
from wl_checker.uri import decode_sub_text, parse_vless, strip_query_param
from wl_checker.country import format_wl_uri
from wl_checker.validation import validate_files

U1 = "11111111-2222-4333-8444-555555555555"
U2 = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


def vless(uuid=U1, host="node.example.org", port=443, query="type=tcp&security=tls&sni=example.org", label="node"):
    return f"vless://{uuid}@{host}:{port}?{query}#{label}"


class ConfigTests(unittest.TestCase):
    def test_defaults_and_env_precedence(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.toml"
            cfg_path.write_text('state_dir = "/tmp/a"\nmax_servers = 4\n', encoding="utf-8")
            cfg = load_config(str(cfg_path))
            self.assertEqual(cfg.max_servers, 4)
            self.assertEqual(cfg.state_dir, "/tmp/a")
            with mock.patch.dict(os.environ, {"WL_MAX_SERVERS": "7", "WL_PUSH_TOKEN": "secret-token"}):
                env_cfg = load_config(str(cfg_path))
            self.assertEqual(env_cfg.max_servers, 7)
            self.assertEqual(env_cfg.public_dict()["push_token"], "***")
            self.assertNotIn("secret-token", json.dumps(env_cfg.public_dict()))

    def test_rejects_unknown_keys(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.json"
            p.write_text('{"nope": 1}', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config(str(p))

    def test_extra_sources_from_json_and_env(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "c.json"
            p.write_text(json.dumps({"extra_sources": [["one", ["https://example.org/a.txt"]]]}), encoding="utf-8")
            cfg = load_config(str(p))
            self.assertEqual(cfg.extra_sources, [("one", ["https://example.org/a.txt"])])
            with mock.patch.dict(os.environ, {"WL_EXTRA_SOURCES": "two=https://example.net/b.txt"}):
                cfg2 = load_config()
            self.assertEqual(cfg2.extra_sources, [("two", ["https://example.net/b.txt"])])


    def test_panel_checker_config_autodiscovery_and_source_filters(self):
        with tempfile.TemporaryDirectory() as td:
            panel_cfg = Path(td) / "checker_config.json"
            panel_cfg.write_text(json.dumps({
                "state_dir": td,
                "max_servers": 3,
                "use_index": False,
                "whitelist_source_ids": ["mine"],
                "extra_sources": [["mine", ["https://example.org/list.txt"]]],
            }), encoding="utf-8")
            with mock.patch.dict(os.environ, {"WL_STATE_DIR": td}, clear=False):
                cfg = load_config()
            self.assertEqual(cfg.max_servers, 3)
            self.assertFalse(cfg.use_index)
            self.assertEqual(cfg.whitelist_source_ids, ["mine"])
            source_mod = __import__("wl_checker.sources", fromlist=["load_wl_sources"])
            with mock.patch.object(source_mod, "fetch_url", side_effect=AssertionError("index must not be fetched")):
                sources = source_mod.load_wl_sources(cfg)
            self.assertEqual(sources, [("mine", ["https://example.org/list.txt"])])

    def test_toml_fallback_parser(self):
        from wl_checker.config import _parse_toml_fallback
        raw = '# comment\nstate_dir = "/tmp/x" # tail\nmax_servers = 3\nmin_speed_mbps = 12.5\nbool = true\nextra_sources = [["id", ["https://example.org/a"]]]\n'
        data = _parse_toml_fallback(raw)
        self.assertEqual(data["state_dir"], "/tmp/x")
        self.assertEqual(data["max_servers"], 3)
        self.assertEqual(data["min_speed_mbps"], 12.5)
        self.assertTrue(data["bool"])
        self.assertEqual(data["extra_sources"], [["id", ["https://example.org/a"]]])


class UriTests(unittest.TestCase):
    def test_parse_vless_basic_tls(self):
        cand = parse_vless(vless())
        self.assertIsNotNone(cand)
        self.assertEqual(cand["host"], "node.example.org")
        self.assertEqual(cand["port"], 443)
        self.assertEqual(cand["net"], "tcp")
        self.assertEqual(cand["sec"], "tls")
        self.assertEqual(cand["outbound"]["streamSettings"]["tlsSettings"]["serverName"], "example.org")

    def test_parse_vless_reality_ws_and_xhttp(self):
        q = "type=ws&security=reality&pbk=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA&sid=abcd&sni=example.org&path=%2Fws&host=cdn.example.org"
        c = parse_vless(vless(query=q))
        self.assertEqual(c["net"], "ws")
        self.assertEqual(c["outbound"]["streamSettings"]["realitySettings"]["shortId"], "abcd")
        self.assertEqual(c["outbound"]["streamSettings"]["wsSettings"]["path"], "/ws")
        c2 = parse_vless(vless(query="type=xhttp&security=tls&mode=auto&path=%2Fx"))
        self.assertEqual(c2["outbound"]["streamSettings"]["xhttpSettings"]["mode"], "auto")

    def test_reject_bad_and_private_hosts_and_encryption(self):
        self.assertIsNone(parse_vless(vless(host="10.255.255.1")))
        self.assertIsNone(parse_vless(vless(host="127.0.0.1")))
        self.assertIsNone(parse_vless("trojan://" + U1 + "@198.51.100.10:443#x"))
        self.assertIsNone(parse_vless(vless(query="type=tcp&encryption=aes&security=tls")))
        self.assertIsNone(parse_vless(vless(query="type=tcp&security=reality&sni=example.org")))

    def test_strip_allow_insecure_and_format_label(self):
        cleaned = strip_query_param(vless(query="type=tcp&security=tls&allowInsecure=1"), "allowInsecure")
        self.assertNotIn("allowInsecure", cleaned)
        formatted = format_wl_uri(vless(), "⚪ LTE · Белые списки 1 🇩🇪")
        self.assertTrue(formatted.startswith(vless().split("#")[0] + "#"))
        self.assertTrue(formatted.endswith("%F0%9F%87%A9%F0%9F%87%AA"))

    def test_decode_plain_and_base64(self):
        raw = base64.b64encode((vless() + "\n" + vless(uuid=U2)).encode()).decode()
        lines = decode_sub_text(raw)
        self.assertEqual(len(lines), 2)
        self.assertEqual(len(decode_sub_text(vless() + "\n" + vless(uuid=U2))), 2)


class SpeedRankingCacheTests(unittest.TestCase):
    def test_compute_mbps(self):
        spd, ok = compute_mbps(2_500_000, 1.2, 0.2, 10.0)
        self.assertTrue(ok)
        self.assertGreater(spd, 10.0)
        self.assertEqual(compute_mbps(1000, 1.0, 0.1), (0.0, False))
        self.assertEqual(compute_mbps(2_500_000, 10.0, 0.1, 50.0)[1], False)

    def test_ranking_prefers_reliability(self):
        now = 1_800_000_000
        good = {"key_str": "k-good", "speed_mbps": 20.0, "ttfb_ms": 200}
        flaky = {"key_str": "k-flaky", "speed_mbps": 60.0, "ttfb_ms": 100}
        history = {profile_id("k-good"): [[now - 10, True], [now - 20, True]], profile_id("k-flaky"): [[now - 10, False]]}
        ranked = rank_candidates([flaky, good], history, [], {}, now, 1800)
        self.assertEqual(ranked[0]["key_str"], "k-good")
        updated = update_history(history, {"k-good": False}, now)
        self.assertEqual(updated[profile_id("k-good")][-1], [now, False])

    def test_cache_roundtrip_and_pruning(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(state_dir=td)
            save_speed_cache(cfg, {"a": {"tested_at": 1, "passed": True}})
            self.assertEqual(load_speed_cache(cfg), {})
            import time
            save_speed_cache(cfg, {"a": {"tested_at": time.time(), "passed": True, "speed_mbps": 12}})
            self.assertIn("a", load_speed_cache(cfg))


class PublishTests(unittest.TestCase):
    def test_atomic_writers(self):
        with tempfile.TemporaryDirectory() as td:
            t = os.path.join(td, "a.txt")
            write_text_atomic(t, "hello\n")
            self.assertEqual(Path(t).read_text(), "hello\n")
            j = os.path.join(td, "a.json")
            write_json_atomic(j, {"ok": True, "n": 1})
            self.assertEqual(json.loads(Path(j).read_text())["n"], 1)

    def test_http_push_adapter_with_loopback_server(self):
        captured = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                captured["auth"] = self.headers.get("Authorization")
                captured["body"] = json.loads(self.rfile.read(length))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

            def log_message(self, *args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            cfg = Config(push_url=f"http://127.0.0.1:{srv.server_port}/push", push_token="tok")
            res = push_http({"links": "x", "status": {}}, cfg)
            self.assertTrue(res["pushed"])
            self.assertEqual(captured["auth"], "Bearer tok")
            self.assertEqual(captured["body"]["links"], "x")
            disabled = push_http({"x": 1}, Config())
            self.assertFalse(disabled["enabled"])
            with self.assertRaises(ValueError):
                push_http({}, Config(push_url="http://example.org/push"))
        finally:
            srv.shutdown()
            srv.server_close()


class ValidationTests(unittest.TestCase):
    def test_valid_and_invalid_files(self):
        with tempfile.TemporaryDirectory() as td:
            good = Path(td) / "good.txt"
            good.write_text(vless() + "\n" + vless(uuid=U2, host="node2.example.net") + "\n", encoding="utf-8")
            ok, errors = validate_files([str(good)])
            self.assertTrue(ok, errors)
            bad = Path(td) / "bad.txt"
            bad.write_text("vless://not-a-uuid@198.51.100.1:443#x\n", encoding="utf-8")
            ok, errors = validate_files([str(bad)])
            self.assertFalse(ok)
            ok, errors = validate_files([str(good)], ["node2.example.net"])
            self.assertFalse(ok)


class PipelineAndCliTests(unittest.TestCase):
    def test_empty_pipeline_creates_valid_state(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(state_dir=td, source_host="unit-test")
            with mock.patch("wl_checker.pipeline.load_wl_sources", return_value=[]):
                count = run_with_status(cfg, verbose=False)
            self.assertEqual(count, 0)
            status = json.loads(Path(cfg.out_json).read_text(encoding="utf-8"))
            self.assertEqual(status["source_host"], "unit-test")
            self.assertEqual(status["selected_count"], 0)
            self.assertEqual(status["selected"], [])
            self.assertTrue(Path(cfg.freshness).exists())
            fresh = json.loads(Path(cfg.freshness).read_text(encoding="utf-8"))
            self.assertEqual(fresh["result"], "empty")

    def test_cli_version_config_validate_healthcheck(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["--version"])
        self.assertEqual(rc, 0)
        self.assertIn(__version__, buf.getvalue())
        with tempfile.TemporaryDirectory() as td:
            cfgp = Path(td) / "c.json"
            cfgp.write_text(json.dumps({"state_dir": td, "push_token": "xyz"}), encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["print-config", "--config", str(cfgp)])
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["state_dir"], td)
            self.assertEqual(data["push_token"], "***")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["--healthcheck", "--config", str(cfgp)])
            self.assertIn(rc, (0, 1))
            report = json.loads(buf.getvalue())
            self.assertIn("checks", report)

    def test_cli_validate_exit_codes(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "l.txt"
            p.write_text(vless() + "\n", encoding="utf-8")
            self.assertEqual(cli_main(["validate", str(p)]), 0)
            p.write_text("not-a-link\n", encoding="utf-8")
            self.assertEqual(cli_main(["validate", str(p)]), 1)


class SchemaFixtureTests(unittest.TestCase):
    def test_schemas_are_valid_json_and_fixtures_parse(self):
        schema_dir = ROOT / "docs" / "schemas"
        for name in ("wl_status.schema.json", "wl_remote_status.schema.json", "wl_freshness.schema.json", "wl_links.schema.json"):
            data = json.loads((schema_dir / name).read_text(encoding="utf-8"))
            self.assertEqual(data["$schema"], "https://json-schema.org/draft/2020-12/schema")
        fx = ROOT / "examples" / "fixtures"
        for name in ("wl_status.example.json", "wl_remote_status.example.json", "wl_freshness.example.json"):
            data = json.loads((fx / name).read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict)


if __name__ == "__main__":
    unittest.main(verbosity=2)
