"""Tests for task categories: db.set_list_group/list_categories/rename_category and the
POST /api/tasks/<id>/group, GET /api/categories, POST /api/categories/rename routes."""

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


class CategoryModelTests(unittest.TestCase):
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

    def make(self, title: str, **kwargs) -> dict:
        task, _ = db.create_task(self.conn, title, **kwargs)
        return task

    def test_set_list_group_assigns_a_category(self) -> None:
        task = self.make("Buy printer paper")
        updated = db.set_list_group(self.conn, task["id"], "Errands")
        self.assertEqual(updated["list_group"], "Errands")

    def test_set_list_group_none_clears_the_category(self) -> None:
        task = self.make("Buy printer paper", list_group="Errands")
        updated = db.set_list_group(self.conn, task["id"], None)
        self.assertIsNone(updated["list_group"])

    def test_set_list_group_blank_string_clears_the_category(self) -> None:
        task = self.make("Buy printer paper", list_group="Errands")
        updated = db.set_list_group(self.conn, task["id"], "   ")
        self.assertIsNone(updated["list_group"])

    def test_set_list_group_rejects_non_text(self) -> None:
        task = self.make("Buy printer paper")
        with self.assertRaises(db.ValidationError):
            db.set_list_group(self.conn, task["id"], 5)

    def test_set_list_group_unknown_task_raises_not_found(self) -> None:
        with self.assertRaises(db.TaskNotFoundError):
            db.set_list_group(self.conn, 999999, "Errands")

    def test_list_categories_sorts_az_case_insensitively_and_skips_blank(self) -> None:
        self.make("Buy printer paper", list_group="home")
        self.make("Plan the garden beds", list_group="Errands")
        self.make("Call the dentist", list_group="Errands")
        self.make("Water the plants")
        self.assertEqual(db.list_categories(self.conn), ["Errands", "home"])

    def test_rename_category_updates_every_matching_task(self) -> None:
        first = self.make("Buy printer paper", list_group="Errands")
        second = self.make("Call the dentist", list_group="Errands")
        other = self.make("Plan the garden beds", list_group="Home")
        count = db.rename_category(self.conn, "Errands", "To Do")
        self.assertEqual(count, 2)
        self.assertEqual(db.get_task(self.conn, first["id"])["list_group"], "To Do")
        self.assertEqual(db.get_task(self.conn, second["id"])["list_group"], "To Do")
        self.assertEqual(db.get_task(self.conn, other["id"])["list_group"], "Home")

    def test_rename_category_with_no_matches_returns_zero(self) -> None:
        self.assertEqual(db.rename_category(self.conn, "Nonexistent", "To Do"), 0)

    def test_rename_category_requires_both_names(self) -> None:
        with self.assertRaises(db.ValidationError):
            db.rename_category(self.conn, "", "To Do")
        with self.assertRaises(db.ValidationError):
            db.rename_category(self.conn, "Errands", "")


class CategoryHttpTests(unittest.TestCase):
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

    def make_task(self, title: str = "Plan the garden beds", list_group: str | None = None) -> dict:
        body = {"title": title, "list_group": list_group} if list_group else {"title": title}
        status, created = self.call("POST", "/api/tasks", body)
        self.assertEqual(status, 201)
        return created["task"]

    def test_create_task_accepts_a_category(self) -> None:
        task = self.make_task(list_group="Home")
        self.assertEqual(task["list_group"], "Home")

    def test_group_endpoint_sets_the_category(self) -> None:
        task = self.make_task()
        status, body = self.call("POST", f"/api/tasks/{task['id']}/group", {"list_group": "Errands"})
        self.assertEqual(status, 200)
        self.assertEqual(body["task"]["list_group"], "Errands")

    def test_group_endpoint_requires_the_field(self) -> None:
        task = self.make_task()
        status, _ = self.call("POST", f"/api/tasks/{task['id']}/group", {})
        self.assertEqual(status, 400)

    def test_group_endpoint_unknown_task_is_404(self) -> None:
        status, _ = self.call("POST", "/api/tasks/999999/group", {"list_group": "Errands"})
        self.assertEqual(status, 404)

    def test_categories_endpoint_lists_distinct_categories(self) -> None:
        self.make_task("Buy printer paper", list_group="Errands")
        self.make_task("Call the dentist", list_group="Errands")
        self.make_task("Plan the garden beds", list_group="Home")
        status, body = self.call("GET", "/api/categories")
        self.assertEqual(status, 200)
        self.assertEqual(body["categories"], ["Errands", "Home"])

    def test_rename_category_endpoint_updates_tasks_and_list(self) -> None:
        task = self.make_task("Buy printer paper", list_group="Errands")
        status, body = self.call("POST", "/api/categories/rename", {"from": "Errands", "to": "Chores"})
        self.assertEqual(status, 200)
        self.assertEqual(body["renamed"], 1)
        status, today = self.call("GET", "/api/today")
        row = next(t for t in today["other_today"] if t["id"] == task["id"])
        self.assertEqual(row["list_group"], "Chores")

    def test_rename_category_endpoint_requires_from_and_to(self) -> None:
        status, _ = self.call("POST", "/api/categories/rename", {"from": "Errands"})
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
