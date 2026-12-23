"""Tests for inline task rename: db.rename_task and POST /api/tasks/<id>/rename."""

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


class RenameModelTests(unittest.TestCase):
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

    def make(self, title: str) -> dict:
        task, _ = db.create_task(self.conn, title)
        return task

    def test_rename_replaces_the_whole_title_when_there_is_no_prefix(self) -> None:
        task = self.make("Buy printer paper")
        updated = db.rename_task(self.conn, task["id"], "Buy more printer paper")
        self.assertEqual(updated["title"], "Buy more printer paper")

    def test_rename_keeps_a_stored_bracket_prefix(self) -> None:
        task = self.make("[Garden] Plan the garden beds")
        updated = db.rename_task(self.conn, task["id"], "Plan the spring garden beds")
        self.assertEqual(updated["title"], "[Garden] Plan the spring garden beds")

    def test_rename_trims_and_collapses_whitespace(self) -> None:
        task = self.make("Call the dentist")
        updated = db.rename_task(self.conn, task["id"], "  Call   the   dentist   again  ")
        self.assertEqual(updated["title"], "Call the dentist again")

    def test_rename_rejects_empty_title(self) -> None:
        task = self.make("Call the dentist")
        with self.assertRaises(db.ValidationError):
            db.rename_task(self.conn, task["id"], "   ")

    def test_rename_rejects_titles_over_200_characters(self) -> None:
        task = self.make("Call the dentist")
        with self.assertRaises(db.ValidationError):
            db.rename_task(self.conn, task["id"], "x" * 201)

    def test_rename_rejects_non_text(self) -> None:
        task = self.make("Call the dentist")
        with self.assertRaises(db.ValidationError):
            db.rename_task(self.conn, task["id"], None)

    def test_rename_unknown_task_raises_not_found(self) -> None:
        with self.assertRaises(db.TaskNotFoundError):
            db.rename_task(self.conn, 999999, "New title")


class RenameHttpTests(unittest.TestCase):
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

    def make_task(self, title: str = "Plan the garden beds") -> dict:
        status, created = self.call("POST", "/api/tasks", {"title": title})
        self.assertEqual(status, 201)
        return created["task"]

    def test_rename_endpoint_updates_the_title(self) -> None:
        task = self.make_task()
        status, body = self.call("POST", f"/api/tasks/{task['id']}/rename", {"title": "Plan the vegetable beds"})
        self.assertEqual(status, 200)
        self.assertEqual(body["task"]["title"], "Plan the vegetable beds")
        status, today = self.call("GET", "/api/today")
        row = next(t for t in today["other_today"] if t["id"] == task["id"])
        self.assertEqual(row["title"], "Plan the vegetable beds")

    def test_rename_requires_title_field(self) -> None:
        task = self.make_task()
        status, _ = self.call("POST", f"/api/tasks/{task['id']}/rename", {})
        self.assertEqual(status, 400)
        status, _ = self.call("POST", f"/api/tasks/{task['id']}/rename", {"title": "x", "bogus": 1})
        self.assertEqual(status, 400)

    def test_rename_unknown_task_is_404(self) -> None:
        status, _ = self.call("POST", "/api/tasks/999999/rename", {"title": "Nope"})
        self.assertEqual(status, 404)

    def test_rename_needs_the_write_header(self) -> None:
        task = self.make_task()
        status, _ = self.call(
            "POST", f"/api/tasks/{task['id']}/rename", {"title": "x"}, {"X-GAIL": "0"}
        )
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
