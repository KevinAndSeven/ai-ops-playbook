"""Tests for where a new task lands in sort order: a new open, non-must-do task goes to
the top of Up next; must-do and Later tasks keep the old append-at-the-bottom order."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import db


class UpnextOrderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"GAIL_HOME": str(self.home)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(self.tmp.cleanup)
        path = db.initialize(self.home, 3)
        self.conn = db.connect(path)
        self.addCleanup(self.conn.close)

    def other_today_ids(self) -> list[int]:
        return [task["id"] for task in db.today_snapshot(self.conn)["other_today"]]

    def test_a_new_open_task_lands_at_the_top_of_up_next(self) -> None:
        first, _ = db.create_task(self.conn, "Buy printer paper")
        second, _ = db.create_task(self.conn, "Call the dentist")
        third, _ = db.create_task(self.conn, "Plan the garden beds")
        self.assertEqual(self.other_today_ids(), [third["id"], second["id"], first["id"]])

    def test_a_new_must_do_task_still_lands_at_the_bottom_of_daily_focus(self) -> None:
        first, _ = db.create_task(self.conn, "Buy printer paper", must_do=True)
        second, _ = db.create_task(self.conn, "Call the dentist", must_do=True)
        must_dos = db.today_snapshot(self.conn)["must_dos"]
        self.assertEqual([task["id"] for task in must_dos], [first["id"], second["id"]])

    def test_a_new_later_task_keeps_the_old_bottom_order(self) -> None:
        first, _ = db.create_task(self.conn, "Buy printer paper", later=True)
        second, _ = db.create_task(self.conn, "Call the dentist", later=True)
        later = db.later_tasks(self.conn)
        self.assertEqual([task["id"] for task in later], [first["id"], second["id"]])

    def test_a_task_bumped_out_of_daily_focus_by_the_cap_lands_at_the_top_of_up_next(self) -> None:
        db.create_task(self.conn, "Buy printer paper", must_do=True)
        db.create_task(self.conn, "Call the dentist", must_do=True)
        db.create_task(self.conn, "Plan the garden beds", must_do=True)
        bumped, conflict = db.create_task(self.conn, "Water the plants", must_do=True)
        self.assertTrue(conflict)
        self.assertFalse(bumped["must_do"])
        self.assertTrue(bumped["wanted_must_do"])
        self.assertEqual(self.other_today_ids()[0], bumped["id"])

    def test_manual_reorder_still_works_after_top_inserts(self) -> None:
        first, _ = db.create_task(self.conn, "Buy printer paper")
        second, _ = db.create_task(self.conn, "Call the dentist")
        db.reorder_tasks(self.conn, [first["id"], second["id"]])
        self.assertEqual(self.other_today_ids(), [first["id"], second["id"]])


if __name__ == "__main__":
    unittest.main()
