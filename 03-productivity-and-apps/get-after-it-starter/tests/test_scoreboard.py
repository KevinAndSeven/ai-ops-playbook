"""Scoreboard tab: payload shape, missing/corrupt files, search fields,
the example-data flag, the path fallback, the check CLI, and the HTTP routes."""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import app
import db
import scoreboard


DATA = {
    "version": 3,
    "version_label": "v9.9",
    "generated_date": "2026-11-30",
    "generated_time_et": "9:20 AM ET",
    "last_checked": "2026-12-09, 2:10 AM ET",
    "example_data": True,
    "example_note": "Example data only. Replace this file with your own.",
    "ranking_rule": {"order": ["quality", "speed", "price"], "accuracy_outranks_cost": True},
    "tasks": {
        "coding": {
            "typical_job_assumption": "40K input + 8K output tokens.",
            "headline_pick": "Example Flagship (max)",
            "value_pick": "Example Workhorse (max)",
            "open_pick": "Example Open Model",
            "local_pick": "Example Small Model",
            "models": [
                {
                    "model": "Example Flagship (max)",
                    "tier": "frontier",
                    "pricing": {"input_per_1m": 8.0, "output_per_1m": 40.0, "typical_job_usd": 0.64},
                    "pick_rank": 1,
                    "perf_per_dollar_rank": 7,
                    "tag": "Known",
                    "sources": ["https://a.example/1", "https://a.example/2", "https://a.example/3", "https://a.example/4", "javascript:alert(1)"],
                },
                {"model": "Example Workhorse (max)", "tier": "frontier", "pricing": {"input_per_1m": 2.0, "output_per_1m": 10.0},
                 "pick_rank": 2, "tag": "Likely", "sources": []},
            ],
        },
        "voice": {
            "headline_pick": "TTS: Example Voice Turbo",
            "tts_models": [{"model": "Example Voice Turbo", "tier": "frontier", "pricing": {"per_1m_chars_usd": 30.0},
                            "pick_rank": "2 (range 1-4)", "tag": "Known", "sources": ["https://b.example/tts"]}],
            "s2s_models": [{"model": "Example Managed Agents", "tier": "frontier", "pick_rank": 1, "tag": "Known", "sources": []}],
        },
    },
    "routing_table": [
        {"task_type": "Important work", "primary_model": "Example Flagship", "fallback": "Example Fallback Model",
         "local_option": "Example Open Model", "why": "Accuracy matters more than cost here.", "tag": "Example"},
    ],
    "tier_classes": [
        {"id": "flagship", "label": "Flagship", "blurb": "Maximum reasoning for the hardest work."},
        {"id": "open_local", "label": "Open / local", "blurb": "Open-weight models, hosted or run on your own computer."},
    ],
    "benchmark_columns": [
        {"key": "aa_index", "label": "AA Index", "title": "AA Index", "measures": "A general intelligence yardstick.",
         "why": "One independent score.", "source": "https://example.com/leaderboard", "scale": "0-100", "unit": "", "decimals": 1},
        {"key": "bad_source_col", "label": "Bad Source", "decimals": 1, "source": "not-a-link"},
    ],
    "registry": [
        {
            "key": "example-flagship", "name": "Example Flagship", "provider": "Example Labs", "group": "frontier",
            "weights": "closed", "license": "Proprietary", "input_per_1m": 8.0, "output_per_1m": 40.0,
            "context_window": 1000000, "price_source": "https://a.example/pricing",
            "coding_frontiercode_2_0": 48.8, "reasoning_aa_intelligence_index": 64.8, "reasoning_gpqa_diamond": None,
            "benchmark_sources": ["https://a.example/bench"], "benchmark_date": "2026-11-25",
            "description": "Flagship model. " + "Long text. " * 60, "best_use": "Hardest coding.", "tag": "Known",
            "tier_class": "flagship", "tier_class_tag": "Known", "tier_class_source": "https://example.com/docs",
            "tier_class_basis": "For the hardest work.",
            "bench_columns": {"aa_index": {"value": 64.8, "source": "https://example.com/leaderboard", "date": "2026-12-01", "tag": "Known"}},
            "always_be_aware": "Not sent to the page.", "notes": "Not sent to the page.",
        },
        {
            "key": "example-midtier", "name": "Example Midtier", "provider": "Example Labs", "group": "frontier",
            "weights": "closed", "input_per_1m": 2.0, "output_per_1m": 10.0, "context_window": 1000000,
            "description": "Mid tier.", "tag": "Known",
        },
        {
            "key": "example-open-small", "name": "Example Open Small", "provider": "Open Collective", "group": "open",
            "weights": "open", "license": "Apache 2.0", "input_per_1m": 0.0, "output_per_1m": 0.0,
            "context_window": 262144, "price_source": None, "description": "Local workhorse.",
            "tag": "Known", "tier_class": "open_local", "tier_class_tag": "Known",
        },
        {
            "key": "example-unknown-tier", "name": "Example Unknown Tier", "provider": "Example Labs", "group": "open",
            "weights": "open", "input_per_1m": 0.0, "output_per_1m": 0.0, "description": "Unclassified tier.",
            "tag": "Known", "tier_class": "mystery_tier",
        },
    ],
    "changelog": [{"version": "v1", "date": "2026-11-25", "notes": "First version."}]
    + [{"version": "nightly", "date": f"2026-12-0{n}", "time_et": "2:10 AM ET", "changes": [f"Change {n}. " + "x" * 900]} for n in range(1, 9)],
}


class ScoreboardCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.folder = self.home / "scoreboard"
        self.folder.mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"GAIL_HOME": str(self.home)})
        self.env.start()
        self.addCleanup(self.env.stop)
        scoreboard._CACHE["key"] = None
        scoreboard._CACHE["payload"] = None

    def write(self, data=DATA) -> None:
        if data is not None:
            (self.folder / "data.json").write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


class PayloadShapeTests(ScoreboardCase):
    def test_payload_shape_and_counts(self) -> None:
        self.write()
        payload = scoreboard.build_payload()
        for key in (
            "version_label", "generated_date", "generated_time_et", "last_checked", "file_mtime",
            "ranking_rule", "categories", "routing", "models", "benchmark_columns", "tier_classes",
            "changelog", "counts", "example_data", "example_note",
        ):
            self.assertIn(key, payload)
        self.assertEqual(payload["version_label"], "v9.9")
        self.assertEqual(payload["counts"]["models"], 4)
        self.assertEqual(payload["counts"]["categories"], 2)
        self.assertEqual(payload["counts"]["routing_rows"], 1)
        self.assertEqual(payload["counts"]["changelog_total"], 9)
        self.assertLess(len(json.dumps(payload)), 150_000)

    def test_payload_has_only_the_public_top_level_keys(self) -> None:
        self.write()
        payload = scoreboard.build_payload()
        self.assertEqual(sorted(payload), ['bench_date', 'bench_tag', 'benchmark_columns', 'categories', 'changelog', 'counts', 'example_data', 'example_note', 'file_mtime', 'generated_date', 'generated_time_et', 'last_checked', 'last_checked_at', 'last_checked_label', 'models', 'ranking_rule', 'routing', 'stale_after_hours', 'tier_classes', 'version_label'])
        model = payload["models"][0]
        self.assertFalse(any(key.startswith("fits_") for key in model))
        for category in payload["categories"]:
            self.assertNotIn("paid_picks", category)

    def test_categories_are_trimmed(self) -> None:
        self.write()
        coding, voice = scoreboard.build_payload()["categories"]
        self.assertEqual((coding["key"], coding["label"]), ("coding", "Coding"))
        self.assertEqual(coding["headline_pick"], "Example Flagship (max)")
        self.assertEqual(coding["local_pick"], "Example Small Model")
        first = coding["models"][0]
        self.assertEqual(set(first), {
            "model", "tier", "pick_rank", "perf_per_dollar_rank", "input_per_1m", "output_per_1m",
            "typical_job_usd", "tag", "sources",
        })
        self.assertEqual(first["sources"], ["https://a.example/1", "https://a.example/2", "https://a.example/3"])
        self.assertEqual([model["list"] for model in voice["models"]], ["Text to speech", "Speech to speech"])
        self.assertEqual(voice["models"][0]["per_1m_chars_usd"], 30.0)
        self.assertIsNone(voice["value_pick"])

    def test_routing_and_changelog(self) -> None:
        self.write()
        payload = scoreboard.build_payload()
        self.assertEqual(payload["routing"][0]["primary_model"], "Example Flagship")
        self.assertEqual(set(payload["routing"][0]), {"task_type", "primary_model", "fallback", "local_option", "why", "tag"})
        changelog = payload["changelog"]
        self.assertEqual(len(changelog), 6)
        self.assertEqual(changelog[0]["date"], "2026-12-08")
        self.assertEqual(changelog[-1]["date"], "2026-12-03")
        self.assertLessEqual(len(changelog[0]["changes"][0]), 400)

    def test_last_checked_comes_only_from_data_json(self) -> None:
        self.write()
        payload = scoreboard.build_payload()
        self.assertEqual(payload["last_checked"], "2026-12-09, 2:10 AM ET")
        self.assertEqual(payload["last_checked_at"], "2026-12-09T02:10:00-05:00")
        self.assertEqual(payload["last_checked_label"], "2026-12-09, 2:10 AM ET")
        self.assertEqual(payload["stale_after_hours"], 36)
        self.assertEqual(scoreboard.parse_checked("2026-12-09, 2:10 PM ET").hour, 14)
        self.assertEqual(scoreboard.parse_checked("2026-12-09, 12:05 AM ET").hour, 0)
        self.assertIsNone(scoreboard.parse_checked("yesterday"))


class ExampleFlagTests(ScoreboardCase):
    def test_example_data_true_with_note(self) -> None:
        self.write()
        payload = scoreboard.build_payload()
        self.assertTrue(payload["example_data"])
        self.assertEqual(payload["example_note"], "Example data only. Replace this file with your own.")

    def test_example_data_false_when_absent(self) -> None:
        data = dict(DATA)
        data.pop("example_data", None)
        data.pop("example_note", None)
        self.write(data)
        payload = scoreboard.build_payload()
        self.assertFalse(payload["example_data"])
        self.assertIsNone(payload["example_note"])

    def test_example_note_is_trimmed_to_400_chars(self) -> None:
        data = dict(DATA, example_note="x" * 500)
        self.write(data)
        payload = scoreboard.build_payload()
        self.assertLessEqual(len(payload["example_note"]), 400)

    def test_example_data_is_coerced_to_bool(self) -> None:
        self.write(dict(DATA, example_data="yes"))
        self.assertTrue(scoreboard.build_payload()["example_data"])
        self.write(dict(DATA, example_data=0))
        self.assertFalse(scoreboard.build_payload()["example_data"])


class LinkSanitizingTests(unittest.TestCase):
    def test_only_http_s_links_pass(self) -> None:
        self.assertEqual(
            scoreboard._links(["https://a.example", "javascript:alert(1)", "http://b.example", "ftp://c.example"]),
            ["https://a.example", "http://b.example"],
        )

    def test_links_are_capped_and_deduped(self) -> None:
        urls = [f"https://a.example/{n}" for n in range(5)] + ["https://a.example/0"]
        self.assertEqual(len(scoreboard._links(urls)), scoreboard.MAX_SOURCES)

    def test_first_link_picks_the_first_valid_one(self) -> None:
        self.assertEqual(scoreboard._first_link(["not-a-link", "https://a.example"]), "https://a.example")
        self.assertIsNone(scoreboard._first_link("javascript:alert(1)"))


class SearchHaystackTests(ScoreboardCase):
    def test_models_carry_search_fields(self) -> None:
        self.write()
        flagship, midtier, open_small, unknown_tier = scoreboard.build_payload()["models"]
        for field in (
            "key", "name", "provider", "group", "weights", "license", "input_per_1m", "output_per_1m",
            "context_window", "price_source", "benchmarks", "benchmark_date", "description", "tag", "search", "sources",
        ):
            self.assertIn(field, flagship)
        self.assertNotIn("notes", flagship)
        self.assertNotIn("always_be_aware", flagship)
        self.assertFalse(any(key.startswith("fits_") for key in flagship))
        self.assertLessEqual(len(flagship["description"]), 240)
        self.assertEqual([bench["field"] for bench in flagship["benchmarks"]], ["reasoning_aa_intelligence_index", "coding_frontiercode_2_0"])
        for word in ("example flagship", "example labs", "frontier", "closed", "proprietary", "flagship", "hardest coding"):
            self.assertIn(word, flagship["search"])
        self.assertEqual(flagship["search"], flagship["search"].lower())
        self.assertIn("apache 2.0", open_small["search"])
        self.assertIsNone(midtier["license"])
        self.assertEqual(unknown_tier["tier_class"]["id"], "mystery_tier")

    def test_unknown_tier_class_label_falls_back_to_its_id(self) -> None:
        self.write()
        models = {model["key"]: model for model in scoreboard.build_payload()["models"]}
        tier = models["example-unknown-tier"]["tier_class"]
        self.assertEqual(tier["id"], "mystery_tier")
        self.assertEqual(tier["label"], "mystery_tier")


class MissingAndCorruptTests(ScoreboardCase):
    def test_missing_data_file_is_a_404(self) -> None:
        with mock.patch.object(scoreboard, "SAMPLE_DATA_PATH", self.home / "missing" / "data.json"):
            with self.assertRaises(scoreboard.ScoreboardError) as caught:
                scoreboard.build_payload()
        self.assertEqual(caught.exception.status, 404)
        self.assertEqual(caught.exception.message, "No scoreboard data found.")

    def test_invalid_data_file_is_a_503(self) -> None:
        for bad in ("{not json", "[1, 2]"):
            self.write(bad)
            with self.assertRaises(scoreboard.ScoreboardError) as caught:
                scoreboard.build_payload()
            self.assertEqual(caught.exception.status, 503)
            self.assertEqual(caught.exception.message, "Scoreboard data is unreadable.")

    def test_sparse_data_does_not_crash(self) -> None:
        self.write({})
        payload = scoreboard.build_payload()
        self.assertEqual(payload["models"], [])
        self.assertEqual(payload["categories"], [])
        self.assertEqual(payload["routing"], [])
        self.assertEqual(payload["changelog"], [])
        self.assertIsNone(payload["last_checked_at"])
        self.assertFalse(payload["example_data"])
        self.assertIsNone(payload["example_note"])

    def test_cache_follows_the_file_mtime(self) -> None:
        self.write()
        first = scoreboard.build_payload()
        self.assertIs(scoreboard.build_payload(), first)
        path = self.folder / "data.json"
        path.write_text(json.dumps(dict(DATA, version_label="v10")), encoding="utf-8")
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
        self.assertEqual(scoreboard.build_payload()["version_label"], "v10")


class DataPathTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"GAIL_HOME": str(self.home)})
        self.env.start()
        self.addCleanup(self.env.stop)
        scoreboard._CACHE["key"] = None
        scoreboard._CACHE["payload"] = None

    def test_falls_back_to_the_bundled_example_when_home_has_no_data(self) -> None:
        if not scoreboard.SAMPLE_DATA_PATH.is_file():
            self.skipTest("bundled sample_data/scoreboard/data.json is not in this checkout")
        path, is_bundled = scoreboard.data_path()
        self.assertTrue(is_bundled)
        self.assertEqual(path, scoreboard.SAMPLE_DATA_PATH)

    def test_home_override_takes_priority_over_the_bundled_example(self) -> None:
        folder = self.home / "scoreboard"
        folder.mkdir(parents=True)
        (folder / "data.json").write_text(json.dumps(DATA), encoding="utf-8")
        path, is_bundled = scoreboard.data_path()
        self.assertFalse(is_bundled)
        self.assertEqual(path, folder / "data.json")
        self.assertEqual(scoreboard.build_payload()["version_label"], "v9.9")


class BundledSampleDataTests(unittest.TestCase):
    def setUp(self) -> None:
        if not scoreboard.SAMPLE_DATA_PATH.is_file():
            self.skipTest("bundled sample_data/scoreboard/data.json is not in this checkout")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(os.environ, {"GAIL_HOME": self.tmp.name})
        self.env.start()
        self.addCleanup(self.env.stop)
        scoreboard._CACHE["key"] = None
        scoreboard._CACHE["payload"] = None

    def test_bundled_sample_is_valid_and_public_safe(self) -> None:
        payload = scoreboard.build_payload()
        self.assertGreaterEqual(len(payload["models"]), 15)
        self.assertTrue(payload["example_data"])
        tier_ids = {tier["id"] for tier in payload["tier_classes"]}
        for model in payload["models"]:
            if model["tier_class"]:
                self.assertIn(model["tier_class"]["id"], tier_ids)
        covered = {column["key"]: column["coverage"] for column in payload["benchmark_columns"]}
        self.assertEqual(len(covered), 5)
        for key, coverage in covered.items():
            self.assertGreater(coverage, 0, key)
        serialized = json.dumps(payload).lower()
        # Public example data holds only public facts: no machine paths, tailnet hosts, emails or local addresses.
        for forbidden in ("tailnet", "/home/", "localhost", "192.168.", "@"):
            self.assertNotIn(forbidden, serialized)
        for model in payload["models"]:
            for link in [model["price_source"], *model["sources"]]:
                if link:
                    self.assertTrue(link.startswith("https://"), link)


class CheckCommandTests(ScoreboardCase):
    def test_check_reports_models_coverage_and_warnings(self) -> None:
        self.write()
        path = self.folder / "data.json"
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = scoreboard.main(["check", str(path)])
        self.assertEqual(code, 0)
        output = buffer.getvalue()
        self.assertIn("Models: 4", output)
        self.assertIn("aa_index", output)
        self.assertIn("Warning: unknown tier_class 'mystery_tier'", output)
        self.assertIn("Warning: benchmark column 'bad_source_col' source is not an http(s) link", output)

    def test_check_missing_file_exits_1(self) -> None:
        self.assertEqual(scoreboard.main(["check", str(self.folder / "nope.json")]), 1)

    def test_check_invalid_json_exits_1(self) -> None:
        self.write("{not json")
        self.assertEqual(scoreboard.main(["check", str(self.folder / "data.json")]), 1)

    def test_check_warns_about_a_stale_last_checked(self) -> None:
        self.write(dict(DATA, last_checked="2020-01-01, 9:00 AM ET"))
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            scoreboard.main(["check", str(self.folder / "data.json")])
        self.assertIn("stale", buffer.getvalue().lower())

    def test_usage_without_a_valid_subcommand(self) -> None:
        self.assertEqual(scoreboard.main([]), 1)
        self.assertEqual(scoreboard.main(["bogus"]), 1)
        self.assertEqual(scoreboard.main(["check", "a", "b"]), 1)


class HttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"GAIL_HOME": str(self.home)})
        self.env.start()
        self.addCleanup(self.env.stop)
        db.ensure_runtime(self.home)
        scoreboard._CACHE["key"] = None
        scoreboard._CACHE["payload"] = None
        config = {"must_do_cap": 3, "local_token": "test-only"}
        self.context = app.AppContext(self.home, config)
        self.thread = None
        try:
            self.server = app.GailServer(("127.0.0.1", 0), self.context)
        except PermissionError:
            self.port = 8787
            self.server = mock.Mock(context=self.context, server_address=("127.0.0.1", self.port))
            return
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        if self.thread:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join()

    def call(self, method: str, path: str, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        if self.thread is None:
            conn.sock, peer = socket.socketpair()
            conn.sock.settimeout(5)
            worker = threading.Thread(target=app.GailHandler, args=(peer, ("127.0.0.1", 1), self.server))
            worker.start()
            self.addCleanup(peer.close)
            self.addCleanup(worker.join, 2)
            self.addCleanup(conn.close)
        hdrs = {"Authorization": "Bearer test-only"}
        hdrs.update(headers or {})
        conn.request(method, path, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp.status, resp.getheader("Content-Type"), raw

    def write(self, data=DATA) -> None:
        folder = self.home / "scoreboard"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "data.json").write_text(json.dumps(data), encoding="utf-8")

    def test_static_routes_serve_with_the_right_content_type(self) -> None:
        for path, expected in (
            ("/scoreboard", "text/html"),
            ("/scoreboard.js", "text/javascript"),
            ("/scoreboard.css", "text/css"),
            ("/scoreboard-sort.js", "text/javascript"),
        ):
            status, content_type, raw = self.call("GET", path, headers={"Authorization": ""})
            self.assertEqual(status, 200, path)
            self.assertTrue(content_type.startswith(expected), path)
            self.assertTrue(raw)

    def test_api_requires_session_or_bearer_token(self) -> None:
        self.assertEqual(self.call("GET", "/api/scoreboard", headers={"Authorization": ""})[0], 401)
        self.write()
        browser = {"Authorization": "", "X-Session": self.context.browser_token}
        status, content_type, raw = self.call("GET", "/api/scoreboard", headers=browser)
        self.assertEqual(status, 200)
        self.assertTrue(content_type.startswith("application/json"))
        self.assertEqual(json.loads(raw)["counts"]["models"], 4)
        status, _, _ = self.call("GET", "/api/scoreboard")
        self.assertEqual(status, 200)

    def test_api_404_when_no_data(self) -> None:
        with mock.patch.object(scoreboard, "SAMPLE_DATA_PATH", self.home / "missing" / "data.json"):
            status, content_type, raw = self.call("GET", "/api/scoreboard")
        self.assertEqual(status, 404)
        self.assertTrue(content_type.startswith("application/json"))
        self.assertTrue(json.loads(raw).get("message"))


if __name__ == "__main__":
    unittest.main()
