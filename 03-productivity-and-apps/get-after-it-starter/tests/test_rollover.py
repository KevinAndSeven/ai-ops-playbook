from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import db
from rollover import compute_rollovers


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class RolloverTests(unittest.TestCase):
    def test_calendar_days_cover_dst_and_gap(self) -> None:
        cases = [
            ("2027-03-13", "2027-03-14", 1),
            ("2027-11-06", "2027-11-07", 1),
            ("2027-03-11", "2027-03-14", 3),
        ]
        for old_day, today, expected in cases:
            with self.subTest(old_day=old_day, today=today):
                changes = compute_rollovers(
                    [{"id": 1, "plan_date": old_day, "status": "open"}], today
                )
                self.assertEqual(changes[0]["days"], expected)
                self.assertEqual(changes[0]["plan_date"], today)

    def test_closed_and_later_tasks_do_not_roll(self) -> None:
        tasks = [
            {"id": 1, "plan_date": "2027-03-10", "status": "done"},
            {"id": 2, "plan_date": "2027-03-10", "status": "dropped"},
            {"id": 3, "plan_date": "2027-03-10", "status": "later"},
        ]
        self.assertEqual(compute_rollovers(tasks, "2027-03-14"), [])

    def test_database_rollover_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory(prefix=".test-rollover-", dir=PROJECT_ROOT) as temporary:
            home = Path(temporary)
            database = db.initialize(home)
            conn = db.connect(database)
            now = datetime(2027, 3, 14, 9, 0, tzinfo=db.EASTERN)
            try:
                task, _ = db.create_task(
                    conn,
                    "Call the vendor",
                    plan_date="2027-03-11",
                    must_do=True,
                    now=now,
                )
                self.assertEqual(db.run_rollover(conn, now), 1)
                self.assertEqual(db.run_rollover(conn, now), 0)
                updated = db.get_task(conn, task["id"])
                self.assertEqual(updated["plan_date"], "2027-03-14")
                self.assertEqual(updated["rollover_count"], 3)
                events = conn.execute(
                    "SELECT detail FROM events WHERE task_id = ? AND kind = 'rolled'",
                    (task["id"],),
                ).fetchall()
                self.assertEqual(len(events), 1)
                self.assertEqual(json.loads(events[0]["detail"])["days"], 3)
                self.assertEqual(db.meta_value(conn, "last_rollover_date"), "2027-03-14")
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
