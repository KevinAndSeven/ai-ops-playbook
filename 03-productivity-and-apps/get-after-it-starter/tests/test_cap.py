from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import db


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class CapTests(unittest.TestCase):
    def test_add_and_flag_preserve_wanted_request(self) -> None:
        with tempfile.TemporaryDirectory(prefix=".test-cap-", dir=PROJECT_ROOT) as temporary:
            home = Path(temporary)
            database = db.initialize(home, 3)
            conn = db.connect(database)
            now = datetime(2026, 11, 27, 9, 0, tzinfo=db.EASTERN)
            try:
                for number in range(3):
                    task, conflict = db.create_task(
                        conn, f"Finish result {number}", must_do=True, now=now
                    )
                    self.assertTrue(task["must_do"])
                    self.assertFalse(conflict)
                overflow, conflict = db.create_task(
                    conn, "Finish overflow result", must_do=True, now=now
                )
                self.assertTrue(conflict)
                self.assertFalse(overflow["must_do"])
                self.assertTrue(overflow["wanted_must_do"])
                self.assertEqual(db.open_must_count(conn, "2026-11-27"), 3)

                normal, _ = db.create_task(conn, "Review normal item", now=now)
                flagged, conflict = db.set_task_must_do(conn, normal["id"], True, now)
                self.assertTrue(conflict)
                self.assertFalse(flagged["must_do"])
                self.assertTrue(flagged["wanted_must_do"])

                first = conn.execute(
                    "SELECT id FROM tasks WHERE must_do = 1 ORDER BY id LIMIT 1"
                ).fetchone()["id"]
                db.set_task_must_do(conn, int(first), False, now)
                flagged, conflict = db.set_task_must_do(conn, normal["id"], True, now)
                self.assertFalse(conflict)
                self.assertTrue(flagged["must_do"])
                self.assertFalse(flagged["wanted_must_do"])
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
