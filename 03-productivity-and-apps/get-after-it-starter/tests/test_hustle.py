from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import db
import hustle


NOW = datetime(2026, 12, 10, 12, 0, tzinfo=db.EASTERN)


class HustleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.path = db.initialize(self.home)
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        hustle.ensure_schema(self.conn)

    def test_ensure_schema_is_additive_and_idempotent(self) -> None:
        self.assertEqual(hustle.list_hustles(self.conn)["hustles"], [])
        hustle.create_hustle(self.conn, {"name": "Printable planner shop"}, NOW)
        hustle.ensure_schema(self.conn)
        names = [row["name"] for row in self.conn.execute("SELECT name FROM hustles")]
        self.assertEqual(names, ["Printable planner shop"])

    def test_create_update_validation_and_money(self) -> None:
        created = hustle.create_hustle(
            self.conn,
            {
                "name": "Weekend furniture flips",
                "cash_in": "1250.505",
                "cash_out": 10.004,
                "next_step_due": "2026-12-11",
            },
            NOW,
        )["hustle"]
        self.assertEqual(created["cash_in"], 1250.51)
        self.assertEqual(created["cash_out"], 10.00)
        self.assertEqual(created["net"], 1240.51)
        self.assertEqual(created["status"], "Backlog")
        self.assertIsNone(created["one_liner"])
        self.assertIsNone(created["financial_model"])
        self.assertIsNone(created["leading_metric"])

        with self.assertRaises(hustle.HustleError) as caught:
            hustle.create_hustle(self.conn, {"name": "weekend furniture flips"})
        self.assertEqual(caught.exception.status, 409)

        for payload in (
            {"name": "Bad", "status": "Nope"},
            {"name": "Bad", "next_step_due": "2026-2-1"},
            {"name": "Bad", "cash_in": -1},
            {"name": "Bad", "unknown": True},
        ):
            with self.assertRaises(hustle.HustleError) as caught:
                hustle.create_hustle(self.conn, payload)
            self.assertEqual(caught.exception.status, 400)

        before = created["updated_at"]
        updated = hustle.update_hustle(
            self.conn,
            created["id"],
            {"cash_out": 1300, "blocker": "Waiting on a supplier"},
            NOW + timedelta(seconds=1),
        )["hustle"]
        self.assertEqual(updated["net"], -49.49)
        self.assertTrue(updated["blocked"])
        self.assertNotEqual(updated["updated_at"], before)
        with self.assertRaises(hustle.HustleError) as caught:
            hustle.update_hustle(self.conn, created["id"], {})
        self.assertEqual(caught.exception.status, 400)

    def test_notes_replace_and_add_bump_updated_at(self) -> None:
        item = hustle.create_hustle(self.conn, {"name": "Herb garden starter kits"}, NOW)["hustle"]
        replaced = hustle.set_notes(
            self.conn, item["id"], {"notes": "First"}, NOW + timedelta(minutes=1)
        )["hustle"]
        self.assertEqual(replaced["notes"], "First")
        added = hustle.set_notes(
            self.conn,
            item["id"],
            {"add": "Second"},
            NOW + timedelta(minutes=2),
        )["hustle"]
        self.assertIn("\n\n2026-12-10 12:02 ET: Second", added["notes"])
        self.assertNotEqual(replaced["updated_at"], added["updated_at"])
        with self.assertRaises(hustle.HustleError):
            hustle.set_notes(self.conn, item["id"], {"notes": "a", "add": "b"})

    def test_derived_dates_blocking_and_sorting(self) -> None:
        old = hustle.create_hustle(
            self.conn,
            {"name": "Old one", "next_step_due": "2026-12-09"},
            NOW - timedelta(days=8),
        )["hustle"]
        blocked = hustle.create_hustle(
            self.conn,
            {"name": "Blocked one", "blocker": "Need approval"},
            NOW - timedelta(days=1),
        )["hustle"]
        working = hustle.create_hustle(
            self.conn,
            {"name": "Working one", "status": "Working"},
            NOW,
        )["hustle"]
        self.assertFalse(old["due_overdue"])  # overdue is computed relative to "now", not creation time

        body = hustle.list_hustles(self.conn, NOW)
        self.assertEqual(body["hustles"][0]["id"], working["id"])
        # Old and Blocked both default to status Backlog; within that one group, "blocked
        # first, then oldest update" still applies.
        backlog_ids = [item["id"] for item in body["hustles"] if item["status"] == "Backlog"]
        self.assertEqual(backlog_ids[0], blocked["id"])
        self.assertIn(old["id"], backlog_ids)
        self.assertTrue(next(x for x in body["hustles"] if x["id"] == old["id"])["stale"])
        later = hustle.list_hustles(self.conn, _parse_timestamp(old["updated_at"]) + timedelta(days=7))
        self.assertFalse(next(x for x in later["hustles"] if x["id"] == old["id"])["stale"])
        overdue = hustle.list_hustles(self.conn, NOW + timedelta(days=30))
        self.assertTrue(next(x for x in overdue["hustles"] if x["id"] == old["id"])["due_overdue"])

    def test_archive_remembers_status_and_restore_returns_to_it(self) -> None:
        item = hustle.create_hustle(self.conn, {"name": "Used bike tune-up service", "status": "Working"}, NOW)["hustle"]
        archived = hustle.update_hustle(self.conn, item["id"], {"status": "Archived"}, NOW)["hustle"]
        self.assertEqual(archived["status"], "Archived")
        self.assertEqual(archived["restore_status"], "Working")
        self.assertFalse(archived["due_overdue"])
        restored = hustle.update_hustle(self.conn, item["id"], {"status": archived["restore_status"]}, NOW)["hustle"]
        self.assertEqual(restored["status"], "Working")
        self.assertIsNone(restored["restore_status"])

    def test_manual_order_and_reorder_validation(self) -> None:
        first = hustle.create_hustle(self.conn, {"name": "Candle shop", "status": "Backlog"}, NOW)["hustle"]
        second = hustle.create_hustle(self.conn, {"name": "Soap shop", "status": "Backlog"}, NOW)["hustle"]
        body = hustle.reorder(self.conn, {"status": "Backlog", "ids": [second["id"], first["id"]]})
        self.assertEqual(body["sort_mode"], "manual")
        self.assertEqual(
            [item["id"] for item in body["hustles"] if item["status"] == "Backlog"],
            [second["id"], first["id"]],
        )
        auto = hustle.set_sort_mode(self.conn, {"mode": "auto"})
        self.assertEqual(auto["sort_mode"], "auto")
        manual = hustle.set_sort_mode(self.conn, {"mode": "manual"})
        self.assertEqual(manual["sort_mode"], "manual")

        with self.assertRaises(hustle.HustleError):
            hustle.reorder(self.conn, {"status": "Backlog", "ids": [first["id"]]})
        with self.assertRaises(hustle.HustleError):
            # Archived is excluded from drag reorder entirely (there is nothing to drag).
            hustle.reorder(self.conn, {"status": "Archived", "ids": []})

    def test_financial_model_and_leading_metric_partial_merge(self) -> None:
        item = hustle.create_hustle(
            self.conn,
            {
                "name": "Printable planner shop",
                "one_liner": "Downloadable weekly planner pages.",
                "financial_model": {"unit_price": 12, "unit_cost": 4, "target_units": 100},
                "leading_metric": {"name": "Downloads", "current": 10, "year1_target": 1000},
            },
            NOW,
        )["hustle"]
        self.assertEqual(item["financial_model"]["unit_price"], 12)
        self.assertEqual(item["financial_model"]["unit_margin"], 8)  # derived from price - cost
        self.assertEqual(item["leading_metric"]["current"], 10)

        updated = hustle.update_hustle(
            self.conn, item["id"], {"financial_model": {"unit_cost": 5}}, NOW
        )["hustle"]
        # Partial merge: unit_cost changes, unit_price is untouched, unit_margin recomputes.
        self.assertEqual(updated["financial_model"]["unit_price"], 12)
        self.assertEqual(updated["financial_model"]["unit_cost"], 5)
        self.assertEqual(updated["financial_model"]["unit_margin"], 7)
        self.assertEqual(updated["leading_metric"]["current"], 10)

        cleared = hustle.update_hustle(
            self.conn, item["id"], {"financial_model": None, "leading_metric": None}, NOW
        )["hustle"]
        self.assertIsNone(cleared["financial_model"])
        self.assertIsNone(cleared["leading_metric"])

        with self.assertRaises(hustle.HustleError):
            hustle.create_hustle(self.conn, {"name": "Bad model", "financial_model": {"unit_price": -5}})

    def test_seed_from_file_loads_once_and_refuses_when_not_empty(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            seed_path = Path(folder) / "seed.json"
            seed_path.write_text(
                json.dumps({"hustles": [
                    {"name": "Neighborhood dog walking", "status": "Working"},
                    {"name": "Herb garden starter kits", "status": "Backlog"},
                ]}),
                encoding="utf-8",
            )
            count = hustle.seed_from_file(self.conn, seed_path, NOW)
            self.assertEqual(count, 2)
            names = sorted(row["name"] for row in self.conn.execute("SELECT name FROM hustles"))
            self.assertEqual(names, ["Herb garden starter kits", "Neighborhood dog walking"])
            with self.assertRaises(ValueError):
                hustle.seed_from_file(self.conn, seed_path, NOW)

    def test_tasks_table_is_untouched(self) -> None:
        db.create_task(self.conn, "Existing task", now=NOW)
        before = self.conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        hustle.create_hustle(self.conn, {"name": "Separate project"}, NOW)
        first = self.conn.execute("SELECT id FROM hustles").fetchone()["id"]
        hustle.update_hustle(self.conn, first, {"status_line": "Changed"}, NOW)
        after = self.conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        self.assertEqual(before, after)


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


if __name__ == "__main__":
    unittest.main()
