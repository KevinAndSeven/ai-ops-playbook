from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import backup
import db
import export


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class ExportTests(unittest.TestCase):
    def test_export_contains_required_daily_content(self) -> None:
        with tempfile.TemporaryDirectory(prefix=".test-export-", dir=PROJECT_ROOT) as temporary:
            home = Path(temporary)
            database = db.initialize(home)
            conn = db.connect(database)
            now = datetime(2026, 11, 27, 12, 0, tzinfo=db.EASTERN)
            yesterday = datetime(2026, 11, 26, 9, 0, tzinfo=db.EASTERN)
            try:
                db.create_task(conn, "Land the main result", must_do=True, now=now)
                stale, _ = db.create_task(conn, "Clear the stale task", now=now)
                conn.execute(
                    "UPDATE tasks SET rollover_count = 3 WHERE id = ?", (stale["id"],)
                )
                old, _ = db.create_task(
                    conn,
                    "Finish yesterday result",
                    plan_date="2026-11-26",
                    must_do=True,
                    now=yesterday,
                )
                db.complete_task(conn, old["id"], yesterday)
                conn.execute(
                    "INSERT INTO intake(received_at, filename, raw_text, status) "
                    "VALUES (?, 'synthetic.txt', 'Synthetic', 'unparsed')",
                    (db.utc_timestamp(now),),
                )
                conn.commit()
                summary = export.write_exports(home, now, conn)
            finally:
                conn.close()
            self.assertEqual(summary["date"], "2026-11-27")
            self.assertEqual(summary["must_dos"][0]["title"], "Land the main result")
            self.assertIn("Finish yesterday result", summary["closed_yesterday"])
            self.assertEqual(summary["rolled_stale"][0]["rollover_count"], 3)
            self.assertEqual(summary["unparsed_count"], 1)
            exported = json.loads((home / "exports" / "today-summary.json").read_text(encoding="utf-8"))
            self.assertEqual(exported, summary)
            markdown = (home / "exports" / "today-summary.md").read_text(encoding="utf-8")
            self.assertLessEqual(len(markdown.splitlines()), 12)
            self.assertTrue((home / "exports" / "history" / "2026-11-27.json").exists())


class BackupTests(unittest.TestCase):
    def test_backup_and_restore_test_use_temp_home(self) -> None:
        with tempfile.TemporaryDirectory(prefix=".test-backup-", dir=PROJECT_ROOT) as temporary:
            home = Path(temporary)
            database = db.initialize(home)
            conn = db.connect(database)
            now = datetime(2026, 11, 27, 13, 30, tzinfo=db.EASTERN)
            try:
                db.create_task(conn, "Protect synthetic data", now=now)
            finally:
                conn.close()
            database_backup, json_backup = backup.run_backup(home, now)
            self.assertTrue(database_backup.exists())
            self.assertTrue(json_backup.exists())
            self.assertTrue(backup.restore_test(home))
            leftovers = list((home / "backups").glob("restore-test-*.db"))
            self.assertEqual(leftovers, [])
            log = (home / "logs" / "restore-test.log").read_text(encoding="utf-8")
            self.assertIn("result=ok", log)


if __name__ == "__main__":
    unittest.main()
