"""Tests for subtasks: the db functions and their HTTP routes."""

from __future__ import annotations

import http.client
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


class SubtaskModelTests(unittest.TestCase):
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

    def make_task(self, title: str = "Plan the garden beds") -> dict:
        task, _ = db.create_task(self.conn, title)
        return task

    def test_create_and_list_counts(self) -> None:
        task = self.make_task()
        self.assertEqual(db.list_subtasks(self.conn, task["id"]), [])
        sub = db.create_subtask(self.conn, task["id"], "Buy soil", owner="Taylor")
        self.assertEqual(sub["title"], "Buy soil")
        self.assertEqual(sub["owner"], "Taylor")
        self.assertFalse(sub["done"])
        self.assertEqual(sub["position"], 1)
        db.create_subtask(self.conn, task["id"], "Buy seeds")
        listing = db.list_subtasks(self.conn, task["id"])
        self.assertEqual([item["title"] for item in listing], ["Buy soil", "Buy seeds"])
        total, done = db.subtask_counts(self.conn, task["id"])
        self.assertEqual((total, done), (2, 0))

    def test_create_validates_fields(self) -> None:
        task = self.make_task()
        with self.assertRaises(db.ValidationError):
            db.create_subtask(self.conn, task["id"], "")
        with self.assertRaises(db.ValidationError):
            db.create_subtask(self.conn, task["id"], "x", due_date="not-a-date")
        with self.assertRaises(db.TaskNotFoundError):
            db.create_subtask(self.conn, 999999, "x")

    def test_subtask_counts_attach_to_task_payloads(self) -> None:
        task = self.make_task()
        sub = db.create_subtask(self.conn, task["id"], "Buy soil")
        fetched = db.get_task(self.conn, task["id"])
        self.assertEqual(fetched["subtask_total"], 1)
        self.assertEqual(fetched["subtask_done"], 0)
        db.update_subtask(self.conn, sub["id"], {"done": True})
        fetched = db.get_task(self.conn, task["id"])
        self.assertEqual(fetched["subtask_done"], 1)

        other = self.make_task("No subtasks here")
        fetched_other = db.get_task(self.conn, other["id"])
        self.assertEqual(fetched_other["subtask_total"], 0)
        self.assertEqual(fetched_other["subtask_done"], 0)

    def test_update_fields_and_completion_timestamp(self) -> None:
        task = self.make_task()
        sub = db.create_subtask(self.conn, task["id"], "Buy soil")
        updated = db.update_subtask(
            self.conn, sub["id"], {"title": "Buy potting soil", "owner": "Jordan", "due_date": "2026-12-25", "notes": "Two bags"}
        )
        self.assertEqual(updated["title"], "Buy potting soil")
        self.assertEqual(updated["owner"], "Jordan")
        self.assertEqual(updated["due_date"], "2026-12-25")
        self.assertEqual(updated["notes"], "Two bags")
        self.assertIsNone(updated["completed_at"])

        done = db.update_subtask(self.conn, sub["id"], {"done": True})
        self.assertTrue(done["done"])
        self.assertIsNotNone(done["completed_at"])

        reopened = db.update_subtask(self.conn, sub["id"], {"done": False})
        self.assertFalse(reopened["done"])
        self.assertIsNone(reopened["completed_at"])

        with self.assertRaises(db.ValidationError):
            db.update_subtask(self.conn, sub["id"], {})
        with self.assertRaises(db.ValidationError):
            db.update_subtask(self.conn, sub["id"], {"done": "yes"})
        with self.assertRaises(db.ValidationError):
            db.update_subtask(self.conn, sub["id"], {"bogus": 1})

    def test_reorder_requires_an_exact_id_set(self) -> None:
        task = self.make_task()
        ids = [db.create_subtask(self.conn, task["id"], title)["id"] for title in ("A", "B", "C")]
        reordered = db.reorder_subtasks(self.conn, task["id"], list(reversed(ids)))
        self.assertEqual(reordered, list(reversed(ids)))
        listing = db.list_subtasks(self.conn, task["id"])
        self.assertEqual([item["id"] for item in listing], list(reversed(ids)))

        with self.assertRaises(db.ValidationError):
            db.reorder_subtasks(self.conn, task["id"], ids[:2])
        with self.assertRaises(db.ValidationError):
            db.reorder_subtasks(self.conn, task["id"], [ids[0], ids[0], ids[1]])
        with self.assertRaises(db.ValidationError):
            db.reorder_subtasks(self.conn, task["id"], [])

    def test_soft_delete_and_restore(self) -> None:
        task = self.make_task()
        sub = db.create_subtask(self.conn, task["id"], "Buy soil")
        deleted = db.delete_subtask(self.conn, sub["id"])
        self.assertIsNotNone(deleted["deleted_at"])
        self.assertEqual(db.list_subtasks(self.conn, task["id"]), [])
        restored = db.restore_subtask(self.conn, sub["id"])
        self.assertIsNone(restored["deleted_at"])
        self.assertEqual(len(db.list_subtasks(self.conn, task["id"])), 1)

    def test_promote_creates_top_level_task_and_marks_subtask_done(self) -> None:
        task = self.make_task()
        sub = db.create_subtask(self.conn, task["id"], "Spin off", due_date="2026-12-31", notes="context")
        updated_sub, new_task = db.promote_subtask(self.conn, sub["id"])
        self.assertTrue(updated_sub["done"])
        self.assertEqual(updated_sub["promoted_task_id"], new_task["id"])
        self.assertEqual(new_task["title"], "Spin off")
        self.assertEqual(new_task["due_date"], "2026-12-31")
        self.assertEqual(new_task["notes"], "context")
        self.assertEqual(new_task["plan_date"], task["plan_date"])
        # Promoting again is impossible: the subtask is done, not deleted.
        listing = db.list_subtasks(self.conn, task["id"])
        self.assertEqual(len(listing), 1)
        self.assertTrue(listing[0]["done"])

    def test_promote_deleted_subtask_is_not_found(self) -> None:
        task = self.make_task()
        sub = db.create_subtask(self.conn, task["id"], "Spin off")
        db.delete_subtask(self.conn, sub["id"])
        with self.assertRaises(db.TaskNotFoundError):
            db.promote_subtask(self.conn, sub["id"])

    def test_migration_is_idempotent_on_an_existing_database(self) -> None:
        task = self.make_task("Existing task")
        sub = db.create_subtask(self.conn, task["id"], "Existing subtask")
        # Re-running initialize (the migration path) must not touch existing rows.
        db.initialize(self.home)
        db.initialize(self.home)
        still_there = db.get_subtask(self.conn, sub["id"])
        self.assertEqual(still_there["title"], "Existing subtask")
        self.assertIsNone(still_there["deleted_at"])
        fetched_task = db.get_task(self.conn, task["id"])
        self.assertEqual(fetched_task["subtask_total"], 1)


class SubtasksHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"GAIL_HOME": str(self.home)})
        self.env.start()
        db.ensure_runtime(self.home)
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
        self.env.stop()
        self.tmp.cleanup()

    def call(self, method: str, path: str, body: dict | None = None, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        if self.thread is None:
            conn.sock, peer = socket.socketpair()
            conn.sock.settimeout(5)
            worker = threading.Thread(target=app.GailHandler, args=(peer, ("127.0.0.1", 1), self.server))
            worker.start()
            self.addCleanup(peer.close)
            self.addCleanup(worker.join, 2)
            self.addCleanup(conn.close)
        data = json.dumps(body).encode() if body is not None else None
        hdrs = {"X-GAIL": "1", "Content-Type": "application/json"} if method == "POST" else {}
        hdrs["Authorization"] = "Bearer test-only"
        hdrs.update(headers or {})
        conn.request(method, path, body=data, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        try:
            return resp.status, json.loads(raw)
        except ValueError:
            return resp.status, raw

    def post(self, path: str, body: dict | None = None):
        return self.call("POST", path, body if body is not None else {})

    def make_task(self, title: str = "Plan the garden beds") -> dict:
        status, created = self.post("/api/tasks", {"title": title})
        self.assertEqual(status, 201)
        return created["task"]

    def test_missing_task_is_404_for_every_route(self) -> None:
        self.assertEqual(self.call("GET", "/api/tasks/9999/subtasks")[0], 404)
        self.assertEqual(self.post("/api/tasks/9999/subtasks", {"title": "x"})[0], 404)
        self.assertEqual(self.post("/api/tasks/9999/subtasks/reorder", {"ids": [1]})[0], 404)
        self.assertEqual(self.post("/api/subtasks/9999/update", {"title": "x"})[0], 404)
        self.assertEqual(self.post("/api/subtasks/9999/delete")[0], 404)
        self.assertEqual(self.post("/api/subtasks/9999/restore")[0], 404)
        self.assertEqual(self.post("/api/subtasks/9999/promote")[0], 404)

    def test_create_list_counts_and_validation(self) -> None:
        task = self.make_task()
        status, body = self.call("GET", f"/api/tasks/{task['id']}/subtasks")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"subtasks": [], "total": 0, "done": 0})

        status, created = self.post(f"/api/tasks/{task['id']}/subtasks", {"title": "Buy soil", "owner": "Taylor"})
        self.assertEqual(status, 201)
        sub = created["subtask"]
        self.assertEqual(sub["title"], "Buy soil")
        self.assertEqual(sub["owner"], "Taylor")
        self.assertFalse(sub["done"])

        self.post(f"/api/tasks/{task['id']}/subtasks", {"title": "Buy seeds"})
        status, listing = self.call("GET", f"/api/tasks/{task['id']}/subtasks")
        self.assertEqual(listing["total"], 2)
        self.assertEqual(listing["done"], 0)
        self.assertEqual([item["title"] for item in listing["subtasks"]], ["Buy soil", "Buy seeds"])

        self.assertEqual(self.post(f"/api/tasks/{task['id']}/subtasks", {})[0], 400)
        self.assertEqual(self.post(f"/api/tasks/{task['id']}/subtasks", {"title": ""})[0], 400)
        self.assertEqual(self.post(f"/api/tasks/{task['id']}/subtasks", {"title": "x", "bogus": 1})[0], 400)

    def test_subtask_counts_show_on_today_and_later(self) -> None:
        task = self.make_task()
        _, created = self.post(f"/api/tasks/{task['id']}/subtasks", {"title": "Buy soil"})
        sub_id = created["subtask"]["id"]

        status, today = self.call("GET", "/api/today")
        self.assertEqual(status, 200)
        row = next(t for t in today["other_today"] if t["id"] == task["id"])
        self.assertEqual(row["subtask_total"], 1)
        self.assertEqual(row["subtask_done"], 0)

        self.post(f"/api/subtasks/{sub_id}/update", {"done": True})
        status, today = self.call("GET", "/api/today")
        row = next(t for t in today["other_today"] if t["id"] == task["id"])
        self.assertEqual(row["subtask_done"], 1)

        other = self.make_task("No subtasks here")
        status, today = self.call("GET", "/api/today")
        row = next(t for t in today["other_today"] if t["id"] == other["id"])
        self.assertEqual(row["subtask_total"], 0)

        self.post(f"/api/tasks/{task['id']}/later", {})
        status, later = self.call("GET", "/api/later")
        row = next(t for t in later["tasks"] if t["id"] == task["id"])
        self.assertEqual(row["subtask_total"], 1)
        self.assertEqual(row["subtask_done"], 1)

    def test_reorder_requires_an_exact_id_set(self) -> None:
        task = self.make_task()
        ids = []
        for title in ("A", "B", "C"):
            _, created = self.post(f"/api/tasks/{task['id']}/subtasks", {"title": title})
            ids.append(created["subtask"]["id"])

        status, body = self.post(f"/api/tasks/{task['id']}/subtasks/reorder", {"ids": list(reversed(ids))})
        self.assertEqual(status, 200)
        self.assertEqual(body["ids"], list(reversed(ids)))

        self.assertEqual(self.post(f"/api/tasks/{task['id']}/subtasks/reorder", {"ids": ids[:2]})[0], 400)
        self.assertEqual(self.post(f"/api/tasks/{task['id']}/subtasks/reorder", {"ids": []})[0], 400)

    def test_soft_delete_and_restore(self) -> None:
        task = self.make_task()
        _, created = self.post(f"/api/tasks/{task['id']}/subtasks", {"title": "Buy soil"})
        sub_id = created["subtask"]["id"]

        status, deleted = self.post(f"/api/subtasks/{sub_id}/delete")
        self.assertEqual(status, 200)
        self.assertIsNotNone(deleted["subtask"]["deleted_at"])
        status, listing = self.call("GET", f"/api/tasks/{task['id']}/subtasks")
        self.assertEqual(listing["subtasks"], [])

        status, restored = self.post(f"/api/subtasks/{sub_id}/restore")
        self.assertEqual(status, 200)
        self.assertIsNone(restored["subtask"]["deleted_at"])
        status, listing = self.call("GET", f"/api/tasks/{task['id']}/subtasks")
        self.assertEqual(len(listing["subtasks"]), 1)

    def test_promote_creates_top_level_task(self) -> None:
        task = self.make_task()
        _, created = self.post(
            f"/api/tasks/{task['id']}/subtasks", {"title": "Spin off", "due_date": "2026-12-31", "notes": "context"}
        )
        sub_id = created["subtask"]["id"]
        status, before = self.call("GET", "/api/today")
        before_count = len(before["other_today"]) + len(before["must_dos"])

        status, body = self.post(f"/api/subtasks/{sub_id}/promote")
        self.assertEqual(status, 200)
        self.assertTrue(body["subtask"]["done"])
        self.assertEqual(body["subtask"]["promoted_task_id"], body["task"]["id"])
        self.assertEqual(body["task"]["title"], "Spin off")
        self.assertEqual(body["task"]["due_date"], "2026-12-31")

        status, after = self.call("GET", "/api/today")
        after_count = len(after["other_today"]) + len(after["must_dos"])
        self.assertEqual(after_count, before_count + 1)

    def test_write_needs_header(self) -> None:
        task = self.make_task()
        status, _ = self.call(
            "POST", f"/api/tasks/{task['id']}/subtasks", {"title": "x"}, {"X-GAIL": "0"}
        )
        self.assertEqual(status, 403)

    def test_export_and_backup_are_not_broken_by_subtasks(self) -> None:
        task = self.make_task()
        self.post(f"/api/tasks/{task['id']}/subtasks", {"title": "Buy soil"})
        status, summary = self.call("GET", "/api/export")
        self.assertEqual(status, 200)
        self.assertIn(task["title"], summary["other_today"])

        import backup

        database_gzip, json_gzip = backup.run_backup(self.home)
        self.assertTrue(database_gzip.exists())
        self.assertTrue(json_gzip.exists())
        self.assertTrue(backup.restore_test(self.home))


if __name__ == "__main__":
    unittest.main()
