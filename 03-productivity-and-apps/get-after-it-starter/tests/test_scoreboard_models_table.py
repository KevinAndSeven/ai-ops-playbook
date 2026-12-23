"""Scoreboard models table: benchmark columns, tier classes, the sort helper, and the routes."""

from __future__ import annotations

import copy
import http.client
import json
import os
import shutil
import subprocess
import threading
import unittest
from pathlib import Path
from unittest import mock

import app
import db
import scoreboard
from tests import test_scoreboard
from tests.test_scoreboard import DATA as FULL_DATA


def _legacy_data() -> dict:
    """The shared fixture without the Dec 13 keys, so these tests can add them one at a time."""
    data = copy.deepcopy(FULL_DATA)
    data.pop("benchmark_columns", None)
    data.pop("tier_classes", None)
    data["registry"] = data["registry"][:3]
    for model in data["registry"]:
        for key in ("bench_columns", "tier_class", "tier_class_tag", "tier_class_source", "tier_class_basis", "extra_benchmarks"):
            model.pop(key, None)
    return data


DATA = _legacy_data()


COLUMN_SOURCES = {
    "aa_index": "https://artificialanalysis.ai/leaderboards/models",
    "benchlm_coding": "https://benchlm.ai/coding",
    "terminal_bench": "https://www.tbench.ai/leaderboard",
    "benchlm_agentic": "https://benchlm.ai/agentic",
    "webdev_elo": "https://lmarena.ai/leaderboard/webdev",
}
COLUMN_KEYS = list(COLUMN_SOURCES)
TIER_IDS = ["flagship", "workhorse", "fast", "open_local", "free"]

BENCHMARK_COLUMNS = [
    {
        "key": key,
        "label": key.replace("_", " ").title(),
        "title": key.replace("_", " ").title() + " score",
        "measures": "What this column measures, and how. " * 20,
        "why": "Why the scoreboard keeps it.",
        "source": source,
        "scale": "Elo" if key == "webdev_elo" else "0-100",
        "unit": "%" if key == "terminal_bench" else "",
        "decimals": 0 if key == "webdev_elo" else 1,
        "coverage": 99,
        "models": 99,
    }
    for key, source in COLUMN_SOURCES.items()
] + [
    {"key": "bad key!", "label": "Not a safe id"},
    {"key": "aa_index", "label": "Duplicate key"},
    "not a column",
]

TIER_CLASSES = [
    {"id": "flagship", "label": "Flagship", "blurb": "Maximum reasoning for the hardest work."},
    {"id": "workhorse", "label": "Workhorse", "blurb": "Balanced daily driver."},
    {"id": "fast", "label": "Fast / cheap", "blurb": "Low cost and low latency."},
    {"id": "open_local", "label": "Open / local", "blurb": "Open-weight models. Private data can stay local."},
    {"id": "free", "label": "Free preview", "blurb": "Free preview endpoints. Public data only."},
    {"id": "flagship", "label": "Duplicate id"},
    {"id": "<script>", "label": "Not a safe id"},
]


def _data_v2() -> dict:
    data = copy.deepcopy(DATA)
    data["benchmark_columns"] = copy.deepcopy(BENCHMARK_COLUMNS)
    data["tier_classes"] = copy.deepcopy(TIER_CLASSES)
    fable, _midtier, qwen = data["registry"]
    fable.update(
        bench_columns={
            "aa_index": {"value": 64.8, "source": COLUMN_SOURCES["aa_index"], "date": "2026-11-25", "tag": "Known"},
            "benchlm_coding": {
                "value": 92.3, "source": "https://benchlm.ai/models/claude-fable-5-2", "date": "2026-12-13",
                "tag": "Known", "rank": 3, "of": 186, "evidence": "Verified",
            },
            "terminal_bench": {
                "value": 65.8, "source": COLUMN_SOURCES["terminal_bench"], "date": "2026-12-13", "tag": "Known",
                "agent": "Claude Code", "config": "max reasoning",
            },
            "benchlm_agentic": {"value": None, "source": COLUMN_SOURCES["benchlm_agentic"], "date": "2026-12-13"},
            "webdev_elo": {"value": "1817", "source": COLUMN_SOURCES["webdev_elo"], "date": "2026-12-13"},
            "mystery_bench": {"value": 50.0, "source": "https://a.example/mystery", "date": "2026-12-13"},
        },
        tier_class="flagship",
        tier_class_tag="Known",
        tier_class_source="https://a.example/models/overview",
        tier_class_basis="Vendor: for demanding reasoning and long-horizon agentic work.",
        extra_benchmarks={"swe_bench_pro": {
            "value": 93.0, "who_ran": "Reported by Anthropic", "source": "https://benchlm.ai/benchmarks/swe-bench-pro",
            "date": "2026-12-13", "tag": "Known",
        }},
    )
    qwen.update(
        bench_columns={
            "aa_index": {"value": True, "source": COLUMN_SOURCES["aa_index"], "date": "2026-11-25", "tag": "Known"},
            "benchlm_coding": {
                "value": 55.1, "source": "javascript:alert(1)", "date": "2026-12-01", "tag": "Likely",
                "rank": 72, "of": 186,
            },
            "benchlm_agentic": {"value": float("nan"), "date": "2026-12-13", "tag": "Known"},
            "webdev_elo": {"value": 1500, "source": COLUMN_SOURCES["webdev_elo"], "date": "2026-12-13", "tag": "Known"},
        },
        tier_class="open_local",
        tier_class_tag="Likely",
        tier_class_source="not a link",
        tier_class_basis="Open weights and run locally.",
        extra_benchmarks={"swe_bench_pro": {"value": "high", "who_ran": "Nobody"}},
    )
    return data


DATA_V2 = _data_v2()


def _numeric(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class ModelsTableTests(test_scoreboard.ScoreboardCase):
    def payload(self, data=None) -> dict:
        self.write(DATA_V2 if data is None else data)
        return scoreboard.build_payload()

    def test_benchmark_columns_recompute_coverage(self) -> None:
        payload = self.payload()
        columns = payload["benchmark_columns"]
        self.assertEqual([column["key"] for column in columns], COLUMN_KEYS)
        coverage = {column["key"]: column["coverage"] for column in columns}
        # Stored coverage (99) is ignored; only finite numeric values count.
        self.assertEqual(coverage, {
            "aa_index": 1, "benchlm_coding": 2, "terminal_bench": 1, "benchlm_agentic": 0, "webdev_elo": 1,
        })
        for column in columns:
            self.assertEqual(column["models"], 3)
            self.assertEqual(column["source"], COLUMN_SOURCES[column["key"]])
            self.assertLessEqual(len(column["measures"]), 400)
            for field in ("label", "title", "measures", "why", "source", "scale", "unit", "decimals"):
                self.assertIn(field, column)
        self.assertEqual(columns[2]["unit"], "%")
        self.assertEqual(columns[0]["unit"], "")
        self.assertEqual(columns[4]["decimals"], 0)
        self.assertEqual(payload["bench_date"], "2026-12-13")
        self.assertEqual(payload["bench_tag"], "Known")
        self.assertEqual(payload["counts"]["bench_scored"], 2)
        self.assertEqual(payload["counts"]["tier_classes"], 5)
        self.assertEqual([tier["id"] for tier in payload["tier_classes"]], TIER_IDS)
        self.assertEqual(payload["tier_classes"][2]["label"], "Fast / cheap")
        self.assertNotIn("NaN", json.dumps(payload))

    def test_bench_holds_numeric_values_only(self) -> None:
        payload = self.payload()
        for model in payload["models"]:
            self.assertIsInstance(model["bench"], dict)
            self.assertLessEqual(set(model["bench"]), set(COLUMN_KEYS))
            for entry in model["bench"].values():
                self.assertTrue(_numeric(entry["value"]), entry)
                self.assertLessEqual(set(entry), {"value", "note", "source", "date", "tag"})
        fable, _sonnet, qwen = payload["models"]
        self.assertEqual(list(fable["bench"]), ["aa_index", "benchlm_coding", "terminal_bench"])
        self.assertEqual(list(qwen["bench"]), ["benchlm_coding", "webdev_elo"])

    def test_bench_entries_send_only_what_differs(self) -> None:
        fable, _sonnet, qwen = self.payload()["models"]
        # Same source as the column, different date: only the date is sent.
        self.assertEqual(fable["bench"]["aa_index"], {"value": 64.8, "date": "2026-11-25"})
        # Model page source differs from the column source, so it is sent with the note.
        self.assertEqual(fable["bench"]["benchlm_coding"], {
            "value": 92.3, "note": "#3 of 186, Verified", "source": "https://benchlm.ai/models/claude-fable-5-2",
        })
        self.assertEqual(fable["bench"]["terminal_bench"], {"value": 65.8, "note": "Claude Code, max reasoning"})
        # Unsafe link dropped; date and tag differ from bench_date and bench_tag.
        self.assertEqual(qwen["bench"]["benchlm_coding"], {
            "value": 55.1, "note": "#72 of 186", "date": "2026-12-01", "tag": "Likely",
        })
        self.assertEqual(qwen["bench"]["webdev_elo"], {"value": 1500})

    def test_model_without_bench_entries(self) -> None:
        _fable, sonnet, _qwen = self.payload()["models"]
        self.assertEqual(sonnet["bench"], {})
        self.assertIsNone(sonnet["tier_class"])
        self.assertIsNone(sonnet["swe_bench_pro"])

    def test_tier_class_and_search(self) -> None:
        fable, sonnet, qwen = self.payload()["models"]
        self.assertEqual(fable["tier_class"], {
            "id": "flagship", "label": "Flagship", "tag": "Known", "source": "https://a.example/models/overview",
            "basis": "Vendor: for demanding reasoning and long-horizon agentic work.",
        })
        self.assertIn("flagship", fable["search"])
        self.assertEqual(qwen["tier_class"]["label"], "Open / local")
        self.assertEqual(qwen["tier_class"]["tag"], "Likely")
        self.assertIsNone(qwen["tier_class"]["source"])
        self.assertIn("open / local", qwen["search"])
        self.assertNotIn("flagship", sonnet["search"])
        for model in (fable, sonnet, qwen):
            self.assertEqual(model["search"], model["search"].lower())

    def test_swe_bench_pro(self) -> None:
        fable, _sonnet, qwen = self.payload()["models"]
        self.assertEqual(fable["swe_bench_pro"], {
            "value": 93.0, "source": "https://benchlm.ai/benchmarks/swe-bench-pro", "date": "2026-12-13",
            "tag": "Known", "note": "Reported by Anthropic",
        })
        self.assertIsNone(qwen["swe_bench_pro"])

    def test_old_data_without_new_keys_still_builds(self) -> None:
        payload = self.payload(DATA)
        self.assertEqual(payload["benchmark_columns"], [])
        self.assertEqual(payload["tier_classes"], [])
        self.assertIsNone(payload["bench_date"])
        self.assertEqual(payload["counts"]["bench_scored"], 0)
        self.assertEqual(payload["counts"]["tier_classes"], 0)
        self.assertEqual(payload["counts"]["models"], 3)
        for model in payload["models"]:
            self.assertEqual(model["bench"], {})
            self.assertIsNone(model["tier_class"])
            self.assertIsNone(model["swe_bench_pro"])

    def test_malformed_new_keys_do_not_crash(self) -> None:
        data = copy.deepcopy(DATA)
        data["benchmark_columns"] = "not a list"
        data["tier_classes"] = {"flagship": "Flagship"}
        data["registry"][0].update(bench_columns=[1, 2], tier_class=5, extra_benchmarks="none")
        data["registry"][1].update(bench_columns={"aa_index": 50.0}, tier_class="flagship")
        payload = self.payload(data)
        self.assertEqual(payload["benchmark_columns"], [])
        self.assertEqual(payload["tier_classes"], [])
        fable, sonnet, _qwen = payload["models"]
        self.assertEqual(fable["bench"], {})
        self.assertIsNone(fable["tier_class"])
        # An id with no legend entry falls back to the id as its label.
        self.assertEqual(sonnet["tier_class"]["label"], "flagship")

    def test_terminal_bench_label_names_the_aa_run(self) -> None:
        self.assertIn(("coding_terminal_bench_4_1", "Terminal-Bench 4.1 (AA run)"), scoreboard.BENCHMARK_FIELDS)

    def test_added_payload_stays_small(self) -> None:
        """50 models at today's coverage must add well under 30000 bytes."""
        def registry(with_new: bool) -> list[dict]:
            rows = []
            for n in range(50):
                slug = f"model-{n}"
                item = {
                    "key": slug, "name": f"Model {n}", "provider": f"Provider {n % 9}", "group": "frontier",
                    "weights": "closed", "license": "Proprietary", "input_per_1m": 1.25, "output_per_1m": 10.0,
                    "context_window": 400000, "description": "General model for everyday work. " * 4, "tag": "Known",
                }
                if with_new:
                    page = f"https://benchlm.ai/models/{slug}"
                    bench = {}
                    if n < 29:
                        bench["aa_index"] = {"value": 40.0 + n / 10, "source": COLUMN_SOURCES["aa_index"],
                                             "date": "2026-11-25", "tag": "Known"}
                    if n < 30:
                        bench["benchlm_coding"] = {"value": 60.5, "source": page, "date": "2026-12-13", "tag": "Known",
                                                   "rank": n + 1, "of": 186, "evidence": "Verified"}
                    if n < 23:
                        bench["terminal_bench"] = {"value": 33.3, "source": COLUMN_SOURCES["terminal_bench"],
                                                   "date": "2026-12-13", "tag": "Known", "agent": "Claude Code",
                                                   "config": f"Model {n}(max)", "rank": n + 1}
                    if n < 31:
                        bench["benchlm_agentic"] = {"value": 58.25, "source": page, "date": "2026-12-13", "tag": "Known",
                                                    "rank": n + 1, "of": 188, "evidence": "Verified"}
                    if n < 10:
                        bench["webdev_elo"] = {"value": 1700 - n, "source": COLUMN_SOURCES["webdev_elo"],
                                               "date": "2026-12-13", "tag": "Known", "config": f"Model {n} (xHigh)"}
                    item.update(
                        bench_columns=bench, tier_class=TIER_IDS[n % 5], tier_class_tag="Known",
                        tier_class_source=f"https://platform.example.com/docs/models/{slug}",
                        tier_class_basis="Vendor docs: the default model for most everyday coding and agentic work.",
                    )
                    if n < 30:
                        item["extra_benchmarks"] = {"swe_bench_pro": {
                            "value": 70.1, "who_ran": "Reported by the vendor",
                            "source": "https://benchlm.ai/benchmarks/swe-bench-pro", "date": "2026-12-13", "tag": "Known",
                        }}
                rows.append(item)
            return rows

        def size(data: dict) -> int:
            return len(json.dumps(scoreboard._build(data, 0), separators=(",", ":")))

        old = dict(DATA, registry=registry(False))
        new = dict(DATA, registry=registry(True), benchmark_columns=BENCHMARK_COLUMNS, tier_classes=TIER_CLASSES)
        self.assertLess(size(new) - size(old), 30_000)


class ModelsTableHttpTests(test_scoreboard.ScoreboardCase):
    def setUp(self) -> None:
        super().setUp()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir(exist_ok=True)
        env = mock.patch.dict(os.environ, {"GAIL_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        db.ensure_runtime(self.home)
        self.local_token = "test-only"
        config = {"must_do_cap": 3, "local_token": self.local_token}
        self.context = app.AppContext(self.home, config)
        self.server = app.GailServer(("127.0.0.1", 0), self.context)
        self.port = self.server.server_address[1]
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, path: str):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", path, headers={"Authorization": f"Bearer {self.local_token}"})
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        return response.status, response.getheader("Content-Type"), raw

    def test_api_scoreboard_still_200(self) -> None:
        self.write(DATA_V2)
        status, content_type, raw = self.call("/api/scoreboard")
        self.assertEqual(status, 200)
        self.assertTrue(content_type.startswith("application/json"))
        self.assertNotIn(b"NaN", raw)
        payload = json.loads(raw)
        self.assertEqual([column["key"] for column in payload["benchmark_columns"]], COLUMN_KEYS)
        self.assertEqual(len(payload["tier_classes"]), 5)
        self.assertEqual(payload["models"][0]["tier_class"]["id"], "flagship")

    def test_sort_script_route(self) -> None:
        status, content_type, raw = self.call("/scoreboard-sort.js")
        self.assertEqual(status, 200)
        self.assertTrue(content_type.startswith("text/javascript"))
        self.assertTrue(raw)

    def test_page_loads_sort_script_and_legend(self) -> None:
        status, _, page = self.call("/scoreboard")
        self.assertEqual(status, 200)
        text = page.decode("utf-8")
        self.assertRegex(text, r'src="/scoreboard-sort\.js\?v=[0-9a-f]{12}"')
        self.assertIn('id="sb-legend"', text)
        self.assertIn('id="sb-table"', text)
        # The sort helper has to be loaded before the page script that uses it.
        self.assertLess(text.index("/scoreboard-sort.js"), text.index("/scoreboard.js"))


class SortHelperNodeTests(unittest.TestCase):
    def test_sort_helper_under_node(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        here = Path(__file__).resolve().parent
        candidates = [here / "test_scoreboard_sort.js", here / "tests" / "test_scoreboard_sort.js",
                      db.APP_ROOT / "tests" / "test_scoreboard_sort.js"]
        script = next((path for path in candidates if path.is_file()), None)
        self.assertIsNotNone(script, "tests/test_scoreboard_sort.js is missing")
        result = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"pass [1-9]")


if __name__ == "__main__":
    unittest.main()
