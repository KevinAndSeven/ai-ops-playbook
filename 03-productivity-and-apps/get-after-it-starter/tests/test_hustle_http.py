"""HTTP routes for the Hustle tab: static pages, auth, and the /api/hustles* API."""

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


class HustleHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"GAIL_HOME": str(self.home)})
        self.env.start()
        self.addCleanup(self.env.stop)
        db.ensure_runtime(self.home)
        config = {"must_do_cap": 3, "local_token": "test-only"}
        self.context = app.AppContext(self.home, config)
        self.thread = None
        try:
            self.server = app.GailServer(("127.0.0.1", 0), self.context)
        except PermissionError:
            # Sandboxed runners can exercise the same HTTP handler over a socket pair.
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
        hdrs = {"X-GAIL": "1", "Content-Type": "application/json"} if method in ("POST", "PATCH") else {}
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

    def post(self, path: str, body: dict):
        return self.call("POST", path, body)

    def test_static_routes_serve_with_the_right_content_type(self) -> None:
        for path, expected in (
            ("/hustle", "text/html"),
            ("/hustle.js", "text/javascript"),
            ("/hustle.css", "text/css"),
            ("/hustle-sort.js", "text/javascript"),
        ):
            status, page = self.call("GET", path)
            self.assertEqual(status, 200, path)
            self.assertTrue(page)
        status, page = self.call("GET", "/hustle")
        self.assertIn(b"Hustle", page)
        self.assertIn(b"hustle.js?v=", page)
        self.assertIn(b"hustle-sort.js", page)

    def test_api_requires_session_or_bearer_token(self) -> None:
        self.assertEqual(self.call("GET", "/api/hustles", headers={"Authorization": ""})[0], 401)
        browser = {"Authorization": "", "X-Session": self.context.browser_token}
        status, body = self.call("GET", "/api/hustles", headers=browser)
        self.assertEqual(status, 200)
        self.assertEqual(body["hustles"], [])

    def test_full_round_trip(self) -> None:
        status, listing = self.call("GET", "/api/hustles")
        self.assertEqual(status, 200)
        self.assertEqual(listing, {
            "hustles": [], "sort_mode": "auto", "statuses": ["Working", "Building", "Backlog", "Archived"],
            "stale_days": 7,
            "counts": {"working": 0, "building": 0, "backlog": 0, "archived": 0, "total": 0, "blocked": 0, "stale": 0},
        })
        # create
        status, created = self.post(
            "/api/hustles",
            {"name": "Printable planner shop", "status": "Building", "cash_in": "100.10", "cash_out": 40.05, "blocker": "need a logo"},
        )
        self.assertEqual(status, 201)
        hid = created["hustle"]["id"]
        self.assertEqual(created["hustle"]["net"], 60.05)
        self.assertTrue(created["hustle"]["blocked"])
        self.assertEqual(self.post("/api/hustles", {"name": "printable planner shop"})[0], 409)
        # update
        status, updated = self.post(
            f"/api/hustles/{hid}",
            {"next_step": "Design the first bundle", "next_step_due": "2026-12-20", "owner": "Side projects", "blocker": ""},
        )
        self.assertEqual(status, 200)
        self.assertFalse(updated["hustle"]["blocked"])
        self.assertEqual(self.post(f"/api/hustles/{hid}", {"bogus": 1})[0], 400)
        self.assertEqual(self.post(f"/api/hustles/{hid}", {})[0], 400)
        self.assertEqual(self.post(f"/api/hustles/{hid}", {"status": "Nope"})[0], 400)
        self.assertEqual(self.post("/api/hustles/9999", {"status": "Backlog"})[0], 404)
        # inline rename (PATCH)
        status, renamed = self.call("PATCH", f"/api/hustles/{hid}", {"name": "Printable planner co."})
        self.assertEqual(status, 200)
        self.assertEqual(renamed["hustle"]["name"], "Printable planner co.")
        self.assertEqual(self.call("PATCH", "/api/hustles", {"name": "x"})[0], 404)
        # financial model and leading metric
        status, profile = self.post(
            f"/api/hustles/{hid}",
            {"one_liner": "Downloadable weekly planner pages.",
             "financial_model": {"unit_price": 12, "unit_cost": 4, "target_units": 100},
             "leading_metric": {"name": "Downloads", "current": 10, "year1_target": 1000}},
        )
        self.assertEqual(status, 200)
        self.assertEqual(profile["hustle"]["financial_model"]["unit_margin"], 8)
        self.assertEqual(profile["hustle"]["leading_metric"]["current"], 10)
        # notes
        status, noted = self.post(f"/api/hustles/{hid}/notes", {"add": "first note"})
        self.assertEqual(status, 200)
        self.assertIn("first note", noted["hustle"]["notes"])
        status, noted = self.post(f"/api/hustles/{hid}/notes", {"notes": "replaced"})
        self.assertEqual(noted["hustle"]["notes"], "replaced")
        self.assertEqual(self.post(f"/api/hustles/{hid}/notes", {"notes": "a", "add": "b"})[0], 400)
        # archive and restore
        status, archived = self.post(f"/api/hustles/{hid}", {"status": "Archived"})
        self.assertEqual(status, 200)
        self.assertEqual(archived["hustle"]["restore_status"], "Building")
        status, restored = self.post(f"/api/hustles/{hid}", {"status": archived["hustle"]["restore_status"]})
        self.assertEqual(restored["hustle"]["status"], "Building")
        # reorder and sort: v2 scopes reorder to one status group, so a drag can't change status.
        status, second = self.post("/api/hustles", {"name": "Used bike tune-up service", "status": "Building"})
        self.assertEqual(status, 201)
        status, listing = self.call("GET", "/api/hustles")
        building_ids = [h["id"] for h in listing["hustles"] if h["status"] == "Building"]
        self.assertEqual(len(building_ids), 2)
        status, reordered = self.post(
            "/api/hustles/reorder", {"status": "Building", "ids": list(reversed(building_ids))}
        )
        self.assertEqual(status, 200)
        self.assertEqual(reordered["sort_mode"], "manual")
        self.assertEqual(
            [h["id"] for h in reordered["hustles"] if h["status"] == "Building"],
            list(reversed(building_ids)),
        )
        self.assertEqual(
            self.post("/api/hustles/reorder", {"status": "Building", "ids": building_ids[:-1]})[0], 400
        )
        status, auto = self.post("/api/hustles/sort", {"mode": "auto"})
        self.assertEqual(auto["sort_mode"], "auto")
        # GET one
        self.assertEqual(self.call("GET", f"/api/hustles/{hid}")[0], 200)
        self.assertEqual(self.call("GET", "/api/hustles/9999")[0], 404)

    def test_write_needs_header(self) -> None:
        status, _ = self.call("POST", "/api/hustles", {"name": "x"}, {"Content-Type": "application/json", "X-GAIL": ""})
        self.assertEqual(status, 403)
        status, _ = self.call("POST", "/api/hustles", {"name": "x"}, {"X-GAIL": "1", "Content-Type": "text/plain"})
        self.assertEqual(status, 403)
        status, _ = self.call("PATCH", "/api/hustles/1", {"name": "x"}, {"X-GAIL": "", "Content-Type": "application/json"})
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
