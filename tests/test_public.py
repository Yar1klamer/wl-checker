#!/usr/bin/env python3
"""Офлайн-тесты публичного репозитория wl-checker (без сети и без xray)."""
import base64
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "checker"))


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


import wl_ranking  # noqa: E402
import check_links  # noqa: E402

UUID_A = "11111111-2222-4333-8444-555555555555"
UUID_B = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


def vless(uuid=UUID_A, host="198.51.100.10", port=443, label="node"):
    return f"vless://{uuid}@{host}:{port}?type=tcp&security=tls&sni=example.org#{label}"


class RankingTests(unittest.TestCase):
    def test_rank_prefers_reliable_candidate(self):
        now = 1_700_000_000
        good = {"key_str": "vless://" + UUID_A + "@198.51.100.10:443", "speed_mbps": 25.0, "ttfb_ms": 100}
        flaky = {"key_str": "vless://" + UUID_B + "@198.51.100.11:443", "speed_mbps": 60.0, "ttfb_ms": 80}
        hist = {
            wl_ranking.profile_id(good["key_str"]): [[now - 100, True], [now - 50, True], [now - 10, True]],
            wl_ranking.profile_id(flaky["key_str"]): [[now - 100, False], [now - 50, False], [now - 10, True]],
        }
        ranked = wl_ranking.rank_candidates([flaky, good], hist, [], {}, now, 1800)
        self.assertEqual(ranked[0]["key_str"], good["key_str"])

    def test_update_history_trims_and_hashes(self):
        now = 1_700_000_000
        key = "vless://example"
        old = wl_ranking.update_history({}, {key: True}, now)
        pid = wl_ranking.profile_id(key)
        self.assertEqual(old[pid], [[now, True]])
        events = [[now - 50 * 3600, True], [now - 10, False]]
        trimmed = wl_ranking.update_history({pid: events}, {key: True}, now)
        self.assertTrue(all(now - wl_ranking.HISTORY_SECONDS <= e[0] <= now for e in trimmed[pid]))
        self.assertEqual(len(trimmed[pid]), 2)

    def test_selection_status(self):
        with tempfile.TemporaryDirectory() as td:
            path =Path(td) / "fresh.json"

            def ok_run():
                return 7

            wl_ranking.selection_status(ok_run, path)
            data = json.loads(path.read_text())
            self.assertEqual(data["result"], "ok")
            self.assertEqual(data["selected_count"], 7)

            def bad_run():
                raise RuntimeError("boom")

            with self.assertRaises(RuntimeError):
                wl_ranking.selection_status(bad_run, path)
            data = json.loads(path.read_text())
            self.assertEqual(data["result"], "error")
            self.assertEqual(data["last_success_at_utc"], data["completed_at_utc"])


class CheckLinksTests(unittest.TestCase):
    def test_valid_list_passes(self):
        text = "\n".join([vless(), vless(UUID_B, "203.0.113.7", 8443)]) + "\n"
        self.assertEqual(check_links.validate(text), [])

    def test_forbidden_word_and_private_ip(self):
        text = vless() + "\n" + vless(UUID_B, "10.0.0.5", 443, label="blockedword")
        problems = check_links.validate(text, forbidden=["blockedword"])
        self.assertTrue(any("приватный IP" in p for p in problems))
        self.assertTrue(any("запрещённое слово" in p for p in problems))
        self.assertEqual(check_links.validate(vless(), forbidden=["blockedword"]), [])

    def test_bad_lines(self):
        self.assertTrue(check_links.validate(""))
        self.assertTrue(check_links.validate("ss://abc"))
        self.assertTrue(check_links.validate(vless(uuid="not-a-uuid")))
        self.assertTrue(check_links.validate(vless(port=0)))
        self.assertTrue(check_links.validate("vless://" + UUID_A + "@example.org#a b"))

    def test_cli_exit_codes(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
            fh.write(vless() + "\n")
            good = fh.name
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
            fh.write("vless://bad\n")
            bad = fh.name
        try:
            self.assertEqual(check_links.main([good]), 0)
            self.assertEqual(check_links.main([bad]), 1)
        finally:
            os.unlink(good)
            os.unlink(bad)


class AggregatorTests(unittest.TestCase):
    def test_merge_plain_and_base64(self):
        agg = load(ROOT / "receiver" / "aggregator.py", "aggregator_test")
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
            fh.write(vless() + "\n")
            agg.WL_FILE = fh.name
        try:
            plain = b"trojan://x@example.org:443#base\n"
            merged = agg.merge_subscription(plain).decode()
            self.assertIn("base", merged)
            self.assertIn("vless://", merged)
            b64 = base64.b64encode(b"trojan://x@example.org:443#base\n")
            merged2 = base64.b64decode(agg.merge_subscription(b64)).decode()
            self.assertIn("vless://", merged2)
        finally:
            os.unlink(agg.WL_FILE)


class ProbeTests(unittest.TestCase):
    def test_decode_and_verify(self):
        probe = load(ROOT / "receiver" / "wl_freshness_probe.py", "probe_test")
        base = [
            "vless://" + UUID_B + "@example.org:443?type=ws#base-ws",
            "vless://" + UUID_B + "@example.org:443?type=xhttp#base-xhttp",
            "trojan://x@example.org:443?type=grpc#base-grpc",
        ]
        body = base64.b64encode(("\n".join([vless()] + base) + "\n").encode())
        lines = probe.decode_lines(body)
        self.assertEqual(len(lines), 4)
        self.assertEqual(probe.verify_delivery(lines, [vless()]), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
