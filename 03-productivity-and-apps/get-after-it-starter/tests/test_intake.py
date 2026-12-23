from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

import db
import intake


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class IntakeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix=".test-intake-", dir=PROJECT_ROOT)
        self.home = Path(self.temporary.name)
        db.ensure_runtime(self.home)
        self.config = intake.load_config(self.home)
        self.now = datetime(2026, 11, 27, 10, 0, tzinfo=db.EASTERN)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _write_note(self, name: str, text: str) -> Path:
        path = self.home / "inbox" / name
        path.write_text(text, encoding="utf-8")
        os.chmod(path, 0o600)
        old = time.time() - 10
        os.utime(path, (old, old))
        return path

    def test_mocked_success_creates_tasks_and_moves_file(self) -> None:
        self._write_note("2026-11-27-1000-assistant.md", "Synthetic call notes")

        def fake_model(raw_text, today, config):
            self.assertEqual(raw_text, "Synthetic call notes")
            self.assertEqual(today, "2026-11-27")
            return (
                [
                    {
                        "title": "Send the revised quote",
                        "due_date": "2026-11-28",
                        "must_do": True,
                        "notes": "Use the approved rate",
                    }
                ],
                "mock-model",
            )

        counts = intake.scan_once(
            self.home,
            self.config,
            model_runner=fake_model,
            min_age_seconds=0,
            now=self.now,
        )
        self.assertEqual(counts, {"seen": 1, "parsed": 1, "unparsed": 0})
        conn = db.connect(self.home / "data" / "tasks.db")
        try:
            task = conn.execute("SELECT * FROM tasks").fetchone()
            item = conn.execute("SELECT * FROM intake").fetchone()
            self.assertEqual(task["source"], "voice-notes")
            self.assertEqual(task["intake_id"], item["id"])
            self.assertEqual(item["status"], "parsed")
            self.assertEqual(item["model_used"], "mock-model")
            self.assertEqual(json.loads(item["parsed_json"])["tasks"][0]["title"], "Send the revised quote")
        finally:
            conn.close()
        self.assertTrue((self.home / "inbox" / "processed" / "2026-11-27-1000-assistant.md").exists())

    def test_mocked_failure_keeps_raw_text_unparsed(self) -> None:
        self._write_note("2026-11-27-1010-assistant.txt", "Synthetic notes that must survive")

        def failing_model(raw_text, today, config):
            raise intake.ModelError("synthetic failure")

        counts = intake.scan_once(
            self.home,
            self.config,
            model_runner=failing_model,
            min_age_seconds=0,
            now=self.now,
        )
        self.assertEqual(counts["unparsed"], 1)
        conn = db.connect(self.home / "data" / "tasks.db")
        try:
            item = conn.execute("SELECT * FROM intake").fetchone()
            self.assertEqual(item["status"], "unparsed")
            self.assertEqual(item["raw_text"], "Synthetic notes that must survive")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 0)
        finally:
            conn.close()
        self.assertTrue((self.home / "inbox" / "failed" / "2026-11-27-1010-assistant.txt").exists())


class AllowListTests(unittest.TestCase):
    def _config(self, model, enabled=False):
        return {
            "models": [model],
            "anthropic_enabled": enabled,
            "must_do_cap": 3,
            "port": 8787,
            "backup_destinations": [],
        }

    def test_local_ollama_is_allowed(self) -> None:
        config = self._config(
            {
                "provider": "ollama",
                "url": "http://localhost:11434/api/chat",
                "model": "mock",
                "timeout_s": 5,
            }
        )
        self.assertEqual(intake.validate_config(config)["models"][0]["provider"], "ollama")

    def test_nonlocal_and_unknown_providers_are_rejected(self) -> None:
        nonlocal_config = self._config(
            {
                "provider": "ollama",
                "url": "http://example.com:11434/api/chat",
                "model": "mock",
                "timeout_s": 5,
            }
        )
        with self.assertRaises(intake.ConfigError):
            intake.validate_config(nonlocal_config)
        unknown = self._config(
            {"provider": "other", "url": "http://127.0.0.1:1/api/chat", "model": "mock"}
        )
        with self.assertRaises(intake.ConfigError):
            intake.validate_config(unknown)

    def test_disabled_anthropic_is_never_called(self) -> None:
        calls = []

        def opener(*args, **kwargs):
            calls.append(args)
            raise AssertionError("opener must not be called")

        config = self._config(
            {"provider": "anthropic", "model": "mock", "timeout_s": 5}, enabled=False
        )
        chain = intake.ModelChain(config, opener=opener)
        with self.assertRaises(intake.ModelError):
            chain.extract("Synthetic notes", "2026-11-27")
        self.assertEqual(calls, [])

    def test_prompt_includes_weekday_date_lookup(self) -> None:
        config = self._config(
            {
                "provider": "ollama",
                "url": "http://127.0.0.1:11434/api/chat",
                "model": "mock",
                "timeout_s": 5,
            }
        )
        prompt = intake.ModelChain(config)._prompt("Synthetic notes", "2026-11-27")

        self.assertIn("Today in America/New_York is Friday 2026-11-27", prompt)
        self.assertIn("\nFriday 2026-11-27\n", prompt)
        self.assertIn("\nTuesday 2026-12-01\n", prompt)

    def test_invalid_model_output_gets_one_retry(self) -> None:
        calls = []

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc_value, traceback):
                return False

            def read(self):
                return json.dumps({"message": {"content": "not json"}}).encode("utf-8")

        def opener(*args, **kwargs):
            calls.append(args)
            return FakeResponse()

        config = self._config(
            {
                "provider": "ollama",
                "url": "http://127.0.0.1:11434/api/chat",
                "model": "mock",
                "timeout_s": 5,
            }
        )
        chain = intake.ModelChain(config, opener=opener)
        with self.assertRaises(intake.ModelError):
            chain.extract("Synthetic notes", "2026-11-27")
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
