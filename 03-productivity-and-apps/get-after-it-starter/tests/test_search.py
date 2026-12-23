"""Tests for task search: db.search_tasks and GET /api/tasks/search, /api/tasks/<id>."""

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


class SearchTasksTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"GAIL_HOME": str(self.home), "GAIL_NOW": "2026-12-19T15:00:00Z"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(self.tmp.cleanup)
        path = db.initialize(self.home, 3)
        self.conn = db.connect(path)
        self.addCleanup(self.conn.close)

    def make(self, title, **kwargs):
        task, _ = db.create_task(self.conn, title, **kwargs)
        return task

    def test_case_insensitive_title_match(self) -> None:
        self.make("Call the Dentist")
        results = db.search_tasks(self.conn, "dentist")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["title"], "Call the Dentist")
        self.assertEqual(results[0]["section"], "next")

    def test_matches_notes_and_list_group(self) -> None:
        task = self.make("Ping the vendor", list_group="Renovation")
        db.set_notes(self.conn, task["id"], "Waiting on a callback about the garden beds")
        self.assertEqual(len(db.search_tasks(self.conn, "garden")), 1)
        self.assertEqual(len(db.search_tasks(self.conn, "renovation")), 1)
        snippet = db.search_tasks(self.conn, "garden")[0]["notes_snippet"]
        self.assertIn("garden", snippet)

    def test_matches_due_date(self) -> None:
        self.make("Plan the garden beds", due_date="2026-12-25")
        self.assertEqual(len(db.search_tasks(self.conn, "2026-12-25")), 1)

    def test_multi_word_is_an_and_search(self) -> None:
        self.make("Buy milk and eggs")
        self.make("Buy eggs")
        self.assertEqual(len(db.search_tasks(self.conn, "buy eggs")), 2)
        self.assertEqual(len(db.search_tasks(self.conn, "buy milk")), 1)

    def test_all_statuses_and_sections(self) -> None:
        focus = self.make("Daily focus item", must_do=True)
        other = self.make("Up next item")
        later = self.make("Later item", later=True)
        done = self.make("Done today item")
        db.complete_task(self.conn, done["id"])
        dropped = self.make("Dropped item")
        db.drop_task(self.conn, dropped["id"])
        by_id = {item["id"]: item for item in db.search_tasks(self.conn, "item", limit=50)}
        self.assertEqual(by_id[focus["id"]]["section"], "focus")
        self.assertEqual(by_id[other["id"]]["section"], "next")
        self.assertEqual(by_id[later["id"]]["section"], "later")
        self.assertEqual(by_id[done["id"]]["section"], "done_today")
        self.assertEqual(by_id[dropped["id"]]["section"], "archive")

    def test_done_earlier_section(self) -> None:
        done = self.make("Old finished item")
        db.complete_task(self.conn, done["id"])
        with mock.patch.dict(os.environ, {"GAIL_NOW": "2026-12-20T15:00:00Z"}):
            results = db.search_tasks(self.conn, "finished")
        self.assertEqual(results[0]["section"], "done_earlier")

    def test_title_matches_rank_above_other_field_matches(self) -> None:
        other_field = self.make("Zzz placeholder", list_group="marker-term")
        title_match = self.make("marker-term in the title")
        results = db.search_tasks(self.conn, "marker-term")
        self.assertEqual([item["id"] for item in results], [title_match["id"], other_field["id"]])

    def test_wildcard_characters_are_escaped(self) -> None:
        self.make("50% off coupon")
        self.make("50X off coupon")
        self.assertEqual(len(db.search_tasks(self.conn, "50%")), 1)

    def test_empty_query_returns_no_results(self) -> None:
        self.make("Something")
        self.assertEqual(db.search_tasks(self.conn, ""), [])
        self.assertEqual(db.search_tasks(self.conn, "   "), [])

    def test_limit_is_capped_between_1_and_50(self) -> None:
        for n in range(60):
            self.make(f"Widget {n}")
        self.assertEqual(len(db.search_tasks(self.conn, "widget", limit=1000)), 50)
        self.assertEqual(len(db.search_tasks(self.conn, "widget", limit=0)), 1)

    def test_default_limit_is_20(self) -> None:
        for n in range(25):
            self.make(f"Gadget {n}")
        self.assertEqual(len(db.search_tasks(self.conn, "gadget")), 20)

    def test_search_never_writes_to_the_task(self) -> None:
        task = self.make("Call the dentist")
        before = db.get_task(self.conn, task["id"])
        db.search_tasks(self.conn, "dentist")
        after = db.get_task(self.conn, task["id"])
        self.assertEqual(before, after)


class SearchHttpTests(unittest.TestCase):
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

    def test_search_endpoint_returns_matches(self) -> None:
        status, _ = self.call("POST", "/api/tasks", {"title": "Water the plants"})
        self.assertEqual(status, 201)
        status, body = self.call("GET", "/api/tasks/search?q=plants")
        self.assertEqual(status, 200)
        self.assertEqual(body["query"], "plants")
        self.assertEqual(body["count"], 1)
        self.assertEqual(body["results"][0]["title"], "Water the plants")

    def test_search_endpoint_empty_query(self) -> None:
        status, body = self.call("GET", "/api/tasks/search?q=")
        self.assertEqual(status, 200)
        self.assertEqual(body["results"], [])
        self.assertEqual(body["count"], 0)

    def test_search_endpoint_caps_limit(self) -> None:
        for n in range(10):
            status, _ = self.call("POST", "/api/tasks", {"title": f"Gadget {n}"})
            self.assertEqual(status, 201)
        status, body = self.call("GET", "/api/tasks/search?q=gadget&limit=2")
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 2)

    def test_task_detail_endpoint_returns_full_task(self) -> None:
        status, created = self.call("POST", "/api/tasks", {"title": "Reference task", "notes": "Full note text"})
        self.assertEqual(status, 201)
        task_id = created["task"]["id"]
        status, body = self.call("GET", f"/api/tasks/{task_id}")
        self.assertEqual(status, 200)
        self.assertEqual(body["task"]["title"], "Reference task")
        self.assertEqual(body["task"]["notes"], "Full note text")

    def test_task_detail_endpoint_404_for_unknown_id(self) -> None:
        status, _ = self.call("GET", "/api/tasks/999999")
        self.assertEqual(status, 404)

    def test_existing_endpoints_still_work(self) -> None:
        self.assertEqual(self.call("GET", "/api/today")[0], 200)
        self.assertEqual(self.call("GET", "/api/later")[0], 200)


if __name__ == "__main__":
    unittest.main()
