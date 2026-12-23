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
import planner


class PlannerHome(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"GAIL_HOME": str(self.home), "GAIL_NOW": "2026-11-27T15:00:00Z"})
        self.env.start()
        self.path = db.initialize(self.home, 3)
        self.conn = db.connect(self.path)
        planner.ensure_schema(self.conn)

    def tearDown(self) -> None:
        self.conn.close()
        self.env.stop()
        self.tmp.cleanup()

    def task(self, title: str = "Placeholder item") -> int:
        task, _ = db.create_task(self.conn, title)
        return int(task["id"])


class ModelTests(PlannerHome):
    def test_empty_state_has_three_blank_targets_and_no_quarter(self) -> None:
        s = planner.state(self.conn)
        self.assertIsNone(s["quarter"])
        self.assertEqual([t["slot"] for t in s["day"]["targets"]], [1, 2, 3])
        self.assertTrue(all(t["empty"] for t in s["day"]["targets"]))
        self.assertEqual(s["today"], "2026-11-27")

    def test_week_number_math(self) -> None:
        self.assertEqual(planner.week_number_for("2026-11-23", "2026-11-23"), 1)
        self.assertEqual(planner.week_number_for("2026-11-23", "2026-11-29"), 1)
        self.assertEqual(planner.week_number_for("2026-11-23", "2026-11-30"), 2)
        self.assertEqual(planner.week_number_for("2026-11-23", "2026-11-22"), 0)
        self.assertEqual(planner.week_number_for("2026-11-23", "2027-02-21"), 13)
        self.assertEqual(planner.week_number_for("2026-11-23", "2027-02-22"), 14)

    def test_quarter_goals_cap_and_progress(self) -> None:
        planner.set_quarter(self.conn, {"start_date": "2026-11-23", "title": "Q placeholder"})
        s = planner.state(self.conn)
        self.assertEqual(s["quarter"]["week_number"], 1)
        self.assertEqual(s["quarter"]["end_date"], "2027-02-21")
        for n in range(3):
            planner.create_goal(self.conn, {"title": f"Goal {n}", "milestones": ["a", {"text": "b", "done": True}]})
        with self.assertRaises(planner.PlannerConflict):
            planner.create_goal(self.conn, {"title": "Fourth"})
        goal = planner.state(self.conn)["goals"][0]
        self.assertEqual(goal["progress"]["percent"], 50)
        tid = self.task()
        planner.set_link(self.conn, {"task_id": tid, "goal_id": goal["id"]})
        db.complete_task(self.conn, tid)
        goal = planner.state(self.conn)["goals"][0]
        self.assertEqual(goal["progress"]["items_done"], 1)
        self.assertEqual(goal["progress"]["percent"], 67)
        planner.delete_goal(self.conn, goal["id"])
        planner.create_goal(self.conn, {"title": "Replacement"})
        positions = [g["position"] for g in planner.state(self.conn)["goals"]]
        self.assertEqual(sorted(positions), [1, 2, 3])

    def test_day_target_linked_to_task_syncs_both_ways(self) -> None:
        tid = self.task("Placeholder linked")
        planner.set_day_target(self.conn, 1, {"task_id": tid, "time_blocks": ["09:30", "09:00", "09:00"]})
        t = planner.state(self.conn)["day"]["targets"][0]
        self.assertEqual(t["text"], "Placeholder linked")
        self.assertEqual(t["time_blocks"], ["09:00", "09:30"])
        self.assertFalse(t["done"])
        db.complete_task(self.conn, tid)
        self.assertTrue(planner.state(self.conn)["day"]["targets"][0]["done"])
        db.reopen_task(self.conn, tid)
        self.assertFalse(planner.state(self.conn)["day"]["targets"][0]["done"])
        planner.set_day_target(self.conn, 1, {"done": True})
        self.assertEqual(db.get_task(self.conn, tid)["status"], "done")
        planner.set_day_target(self.conn, 1, {"done": False})
        self.assertEqual(db.get_task(self.conn, tid)["status"], "open")

    def test_same_task_moves_between_slots_and_undo_puts_it_back(self) -> None:
        a, b = self.task("A"), self.task("B")
        planner.set_day_target(self.conn, 1, {"task_id": a})
        planner.set_day_target(self.conn, 2, {"task_id": b})
        planner.set_day_target(self.conn, 1, {"task_id": b})
        targets = planner.state(self.conn)["day"]["targets"]
        self.assertEqual(targets[0]["task"]["id"], b)
        self.assertTrue(targets[1]["empty"])
        planner.set_day_target(self.conn, 2, {"task_id": a})
        targets = planner.state(self.conn)["day"]["targets"]
        self.assertEqual((targets[0]["task"]["id"], targets[1]["task"]["id"]), (b, a))
        planner.undo(self.conn)
        planner.undo(self.conn)
        targets = planner.state(self.conn)["day"]["targets"]
        self.assertEqual((targets[0]["task"]["id"], targets[1]["task"]["id"]), (a, b))

    def test_repointing_to_another_item_takes_its_goal(self) -> None:
        planner.set_quarter(self.conn, {"start_date": "2026-11-23"})
        planner.create_goal(self.conn, {"title": "G"})
        gid = planner.state(self.conn)["goals"][0]["id"]
        linked, plain = self.task("linked"), self.task("plain")
        planner.set_link(self.conn, {"task_id": linked, "goal_id": gid})
        planner.set_day_target(self.conn, 1, {"task_id": linked})
        self.assertEqual(planner.state(self.conn)["day"]["targets"][0]["goal_id"], gid)
        planner.set_day_target(self.conn, 1, {"task_id": plain})
        self.assertIsNone(planner.state(self.conn)["day"]["targets"][0]["goal_id"])

    def test_text_autosaves_merge_into_one_undo(self) -> None:
        planner.set_day(self.conn, {"grateful": "before"})
        planner.set_day(self.conn, {"goal": "x"})
        first = planner.set_day(self.conn, {"grateful": "par"})
        second = planner.set_day(self.conn, {"grateful": "partial text"})
        self.assertEqual(first, second)
        planner.undo(self.conn, second)
        self.assertEqual(planner.state(self.conn)["day"]["grateful"], "before")

    def test_undo_restores_planner_rows_and_task_status(self) -> None:
        tid = self.task()
        planner.set_day_target(self.conn, 2, {"task_id": tid})
        undo_id = planner.set_day_target(self.conn, 2, {"done": True})
        self.assertEqual(db.get_task(self.conn, tid)["status"], "done")
        planner.undo(self.conn, undo_id)
        self.assertEqual(db.get_task(self.conn, tid)["status"], "open")
        planner.undo(self.conn)
        self.assertTrue(planner.state(self.conn)["day"]["targets"][1]["empty"])
        with self.assertRaises(planner.PlannerConflict):
            planner.undo(self.conn)

    def test_undo_only_latest(self) -> None:
        first = planner.set_day(self.conn, {"grateful": "placeholder one"})
        planner.set_day(self.conn, {"goal": "placeholder goal"})
        planner.set_day(self.conn, {"grateful": "placeholder two"})
        with self.assertRaises(planner.PlannerConflict):
            planner.undo(self.conn, first)
        planner.undo(self.conn)
        self.assertEqual(planner.state(self.conn)["day"]["grateful"], "placeholder one")
        self.assertEqual(planner.state(self.conn)["day"]["goal"], "placeholder goal")

    def test_week_targets_preview_review_and_undo_delete(self) -> None:
        planner.set_quarter(self.conn, {"start_date": "2026-11-23"})
        planner.create_goal(self.conn, {"title": "G"})
        gid = planner.state(self.conn)["goals"][0]["id"]
        planner.create_week_target(self.conn, {"text": "Weekly placeholder", "goal_id": gid})
        planner.set_week(self.conn, {"preview": "p", "review_wins": "w"})
        s = planner.state(self.conn)
        wt = s["week"]["targets"][0]
        self.assertEqual(wt["goal_title"], "G")
        self.assertEqual(s["week"]["preview"], "p")
        self.assertTrue(s["weeks"][0]["reviewed"])
        planner.update_week_target(self.conn, wt["id"], {"done": True})
        self.assertEqual(planner.state(self.conn)["weeks"][0]["targets_done"], 1)
        planner.delete_week_target(self.conn, wt["id"])
        self.assertEqual(planner.state(self.conn)["week"]["targets"], [])
        planner.undo(self.conn)
        self.assertEqual(len(planner.state(self.conn)["week"]["targets"]), 1)

    def test_state_can_show_another_week(self) -> None:
        planner.set_quarter(self.conn, {"start_date": "2026-11-23"})
        planner.create_week_target(self.conn, {"text": "Later week placeholder", "week_number": 3})
        s = planner.state(self.conn, week=3)
        self.assertEqual(s["week"]["week_number"], 3)
        self.assertFalse(s["week"]["is_current"])
        self.assertEqual(s["week"]["targets"][0]["text"], "Later week placeholder")
        self.assertTrue(planner.state(self.conn)["week"]["is_current"])

    def test_repointing_a_target_clears_done(self) -> None:
        planner.set_day_target(self.conn, 1, {"text": "first"})
        planner.set_day_target(self.conn, 1, {"done": True})
        planner.set_day_target(self.conn, 1, {"text": "second"})
        self.assertFalse(planner.state(self.conn)["day"]["targets"][0]["done"])

    def test_removed_goal_targets_fall_into_other(self) -> None:
        planner.set_quarter(self.conn, {"start_date": "2026-11-23"})
        planner.create_goal(self.conn, {"title": "G"})
        gid = planner.state(self.conn)["goals"][0]["id"]
        planner.create_week_target(self.conn, {"text": "wt", "goal_id": gid})
        planner.delete_goal(self.conn, gid)
        self.assertIsNone(planner.state(self.conn)["week"]["targets"][0]["goal_id"])

    def test_goal_only_link_keeps_matching_week_target(self) -> None:
        planner.set_quarter(self.conn, {"start_date": "2026-11-23"})
        planner.create_goal(self.conn, {"title": "G"})
        gid = planner.state(self.conn)["goals"][0]["id"]
        planner.create_week_target(self.conn, {"text": "wt", "goal_id": gid})
        wid = planner.state(self.conn)["week"]["targets"][0]["id"]
        tid = self.task()
        planner.set_link(self.conn, {"task_id": tid, "week_target_id": wid})
        planner.set_link(self.conn, {"task_id": tid, "goal_id": gid})
        row = self.conn.execute("SELECT * FROM planner_links WHERE task_id = ?", (tid,)).fetchone()
        self.assertEqual((row["goal_id"], row["week_target_id"]), (gid, wid))
        self.assertEqual(planner.state(self.conn)["week"]["targets"][0]["items"][0]["id"], tid)

    def test_prev_week_and_hour_in_state(self) -> None:
        planner.set_quarter(self.conn, {"start_date": "2026-11-16"})
        planner.set_week(self.conn, {"week_number": 1, "review_wins": "w"})
        s = planner.state(self.conn)
        self.assertEqual(s["quarter"]["week_number"], 2)
        self.assertEqual(s["prev_week"]["week_number"], 1)
        self.assertEqual(s["prev_week"]["review"]["wins"], "w")
        self.assertEqual(s["hour"], 10)

    def test_validation(self) -> None:
        with self.assertRaises(db.ValidationError):
            planner.set_day_target(self.conn, 1, {"time_blocks": ["09:15"], "text": "x"})
        with self.assertRaises(db.ValidationError):
            planner.set_day_target(self.conn, 1, {})
        with self.assertRaises(db.ValidationError):
            planner.set_day(self.conn, {"bogus": 1})
        with self.assertRaises(db.ValidationError):
            planner.create_goal(self.conn, {"title": "no quarter"})
        with self.assertRaises(db.ValidationError):
            planner.set_day(self.conn, {"grateful": "x" * 501})

    def test_tasks_table_untouched_by_planner_text_writes(self) -> None:
        tid = self.task()
        before = dict(self.conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone())
        planner.set_quarter(self.conn, {"start_date": "2026-11-23"})
        planner.create_goal(self.conn, {"title": "G"})
        planner.set_link(self.conn, {"task_id": tid, "goal_id": planner.state(self.conn)["goals"][0]["id"]})
        planner.set_day_target(self.conn, 3, {"task_id": tid})
        planner.set_day(self.conn, {"goal": "g", "great": "x", "morning_done": True})
        after = dict(self.conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone())
        self.assertEqual(before, after)

    def test_flag(self) -> None:
        with mock.patch.dict(os.environ, {"GAIL_PLANNER": ""}):
            self.assertFalse(planner.enabled(self.home))
            (self.home / "planner.enabled").write_text("")
            self.assertTrue(planner.enabled(self.home))


class HttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"GAIL_HOME": str(self.home), "GAIL_PLANNER": ""})
        self.env.start()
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

    def test_list_and_intake(self):
        self.assertEqual(self.call("GET", "/api/today", headers={"Authorization": ""})[0], 401)
        status, page = self.call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(self.context.browser_token.encode(), page)
        self.assertNotIn(b"test-only", page)
        browser = {"Authorization": "", "X-Session": self.context.browser_token}
        self.assertEqual(self.call("GET", "/api/today", headers=browser)[0], 200)
        status, result = self.call("POST", "/api/tasks", {"title": "Sample", "must_do": True})
        self.assertEqual(status, 201)
        task_id = result["task"]["id"]
        self.assertEqual(self.call("GET", "/api/today")[1]["must_dos"][0]["id"], task_id)
        self.assertEqual(self.call("POST", f"/api/tasks/{task_id}/complete", {})[0], 200)
        status, result = self.call("POST", "/api/intake", {"text": "Sample note"})
        self.assertEqual(status, 201)
        self.assertTrue((self.home / "inbox" / result["name"]).exists())

    def test_flag_off_hides_api_and_page(self) -> None:
        self.assertEqual(self.call("GET", "/api/planner")[0], 404)
        self.assertEqual(self.call("GET", "/plan")[0], 404)
        self.assertEqual(self.call("POST", "/api/planner/day", {"grateful": "x"})[0], 404)
        conn = db.connect(self.context.database)
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE 'planner_%'").fetchall()
        conn.close()
        self.assertEqual(tables, [])

    def test_flag_on_roundtrip_and_write_gate(self) -> None:
        (self.home / "planner.enabled").write_text("")
        status, body = self.call("GET", "/api/planner")
        self.assertEqual(status, 200)
        self.assertIsNone(body["quarter"])
        status, _ = self.call("POST", "/api/planner/day", {"grateful": "x"}, {"X-GAIL": "0"})
        self.assertEqual(status, 403)
        status, body = self.call("POST", "/api/planner/quarter", {"start_date": "2026-11-23"})
        self.assertEqual(status, 200)
        self.assertEqual(body["label"], "Quarter set")
        status, body = self.call("POST", "/api/planner/goals", {"title": "Placeholder goal"})
        gid = body["state"]["goals"][0]["id"]
        status, body = self.call("POST", f"/api/planner/goals/{gid}", {"milestones": ["m1"]})
        self.assertEqual(status, 200)
        status, body = self.call("POST", "/api/planner/day/targets/1", {"text": "Placeholder target", "time_blocks": ["08:00"]})
        self.assertEqual(body["state"]["day"]["targets"][0]["time_blocks"], ["08:00"])
        status, body = self.call("POST", "/api/planner/day/targets/4", {"text": "x"})
        self.assertEqual(status, 400)
        status, body = self.call("POST", "/api/planner/undo", {})
        self.assertEqual(status, 200)
        self.assertTrue(body["state"]["day"]["targets"][0]["empty"])
        status, body = self.call("GET", "/api/planner/marks")
        self.assertEqual(status, 200)
        self.assertTrue(body["has_quarter"])
        status, body = self.call("POST", "/api/planner/day?date=2026-11-20&week=3", {"date": "2026-11-20", "grateful": "past"})
        self.assertEqual(body["state"]["date"], "2026-11-20")
        self.assertEqual(body["state"]["week"]["week_number"], 3)
        status, body = self.call("POST", "/api/planner/undo?date=2026-11-20", {})
        self.assertEqual(body["state"]["date"], "2026-11-20")
        status, body = self.call("GET", "/api/planner?date=bad")
        self.assertEqual(status, 400)
        self.assertEqual(self.call("POST", "/api/planner/nope", {})[0], 404)
        self.assertEqual(self.call("POST", f"/api/planner/goals/{gid}/delete", {})[0], 200)
        self.assertEqual(self.call("GET", "/api/planner")[1]["goals"], [])

    def test_proxied_request_rejected(self) -> None:
        (self.home / "planner.enabled").write_text("")
        status, _ = self.call("GET", "/api/planner", headers={"X-Forwarded-For": "example.com"})
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
