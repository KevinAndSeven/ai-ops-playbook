"""Local HTTP server for The Get After It List."""

from __future__ import annotations

import argparse
import backup
import secrets
import base64
import hashlib
import json
import os
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import db
import planner
import export
import intake
import scoreboard
import hustle


HOST = "127.0.0.1"
MAX_BODY_BYTES = 1_000_000
TASK_ACTION = re.compile(r"^/api/tasks/(\d+)/(complete|reopen|drop|later|today|must_do|notes|undo|rename|group)$")
PLANNER_ROUTE = re.compile(
    r"^/api/planner/(goals|week/targets|day/targets|links)/(\d+)(?:/(delete|clear))?$"
)
UNPARSED_ACTION = re.compile(r"^/api/unparsed/(\d+)/(resolve|dismiss)$")
TASK_DETAIL_ROUTE = re.compile(r"^/api/tasks/(\d+)$")
SUBTASK_LIST_ROUTE = re.compile(r"^/api/tasks/(\d+)/subtasks$")
SUBTASK_REORDER_ROUTE = re.compile(r"^/api/tasks/(\d+)/subtasks/reorder$")
SUBTASK_ACTION_ROUTE = re.compile(r"^/api/subtasks/(\d+)/(update|delete|restore|promote)$")
HUSTLE_ROUTE = re.compile(r"^/api/hustles/(\d+)$")
HUSTLE_NOTES_ROUTE = re.compile(r"^/api/hustles/(\d+)/notes$")


def _header_value(headers: Any, name: str) -> str | None:
    if hasattr(headers, "get"):
        value = headers.get(name)
        if value is not None:
            return str(value)
        value = headers.get(name.lower())
        if value is not None:
            return str(value)
    for key, value in dict(headers).items():
        if str(key).lower() == name.lower():
            return str(value)
    return None


def write_request_allowed(
    headers: Any,
    allowed_origins: set[str] | None = None,
) -> bool:
    if _header_value(headers, "X-GAIL") != "1":
        return False
    content_type = (_header_value(headers, "Content-Type") or "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        return False
    fetch_site = (_header_value(headers, "Sec-Fetch-Site") or "").lower()
    if fetch_site in {"cross-site", "same-site"}:
        return False
    origin = _header_value(headers, "Origin")
    if origin and allowed_origins is not None and origin not in allowed_origins:
        return False
    return True


class AppContext:
    def __init__(self, home: Path, config: dict[str, Any]) -> None:
        self.home = home
        self.config = config
        self.database = db.initialize(home, config["must_do_cap"])
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.browser_token = secrets.token_urlsafe(32)
        self.backup_day = None

    def connection(self):
        return db.connect(self.database)

    def log(self, message: str) -> None:
        path = self.home / "logs" / "app.log"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{db.utc_timestamp()} {message}\n")
        os.chmod(path, 0o600)

    def maintenance(self) -> int:
        with self.lock:
            conn = self.connection()
            try:
                current = db.utc_now()
                changed = db.run_rollover(conn, current)
                if changed:
                    export.write_exports(self.home, now=current, conn=conn)
                    self.log(f"rollover count={changed}")
                return changed
            finally:
                conn.close()

    def write_export(self) -> dict[str, Any]:
        with self.lock:
            conn = self.connection()
            try:
                current = db.utc_now()
                return export.write_exports(self.home, now=current, conn=conn)
            finally:
                conn.close()

    def daily_backup(self) -> None:
        day = db.today_string()
        if self.backup_day != day:
            with self.lock:
                backup.run_backup(self.home)
                self.backup_day = day

    def startup(self) -> None:
        self.daily_backup()
        self.maintenance()
        self.write_export()


class RolloverTicker(threading.Thread):
    def __init__(self, context: AppContext) -> None:
        super().__init__(name="gail-rollover", daemon=True)
        self.context = context

    def run(self) -> None:
        while not self.context.stop_event.wait(60):
            try:
                self.context.maintenance()
                self.context.daily_backup()
            except Exception:
                self.context.log("rollover or backup failed")


class GailServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], context: AppContext) -> None:
        self.context = context
        super().__init__(address, GailHandler)


class GailHandler(BaseHTTPRequestHandler):
    server: GailServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format_string: str, *args: Any) -> None:
        return

    def _allowed_origins(self) -> set[str]:
        port = self.server.server_address[1]
        origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
        return origins

    def _local_access(self) -> bool:
        origin = self.headers.get("Origin")
        allowed = self._allowed_origins()
        if (f"http://{self.headers.get('Host')}" not in allowed
                or (origin and origin not in allowed)
                or "X-Forwarded-For" in self.headers or "Forwarded" in self.headers):
            self.close_connection = True
            self._error(403, "Local requests only.")
            return False
        if urllib.parse.urlparse(self.path).path.startswith("/api/") and self.path != "/api/health":
            context = self.server.context
            token = context.config.get("local_token")
            auth = self.headers.get("Authorization", "").encode()
            session = self.headers.get("X-Session", "").encode()
            if not (token and secrets.compare_digest(auth, f"Bearer {token}".encode())
                    or secrets.compare_digest(session, context.browser_token.encode())):
                self.close_connection = True
                self._error(401, "Local token required. Reload the page after a restart.")
                return False
        return True

    def _send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            f"default-src 'self'; script-src 'self' '{THEME_BOOT_HASH}'; style-src 'self'; img-src 'self'; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
            "frame-ancestors 'none'",
        )
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: Any) -> None:
        body = (json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"message": message})

    def _read_json(self) -> dict[str, Any]:
        length_text = self.headers.get("Content-Length")
        if length_text is None:
            raise db.ValidationError("Content-Length is required")
        try:
            length = int(length_text)
        except ValueError as exc:
            raise db.ValidationError("Content-Length is invalid") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise db.ValidationError("request body is too large")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise db.ValidationError("request body must be valid JSON") from exc
        if not isinstance(payload, dict):
            raise db.ValidationError("request body must be a JSON object")
        return payload

    def _static(self, path: str) -> bool:
        files = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/app.css": ("app.css", "text/css; charset=utf-8"),
            # Design tokens and the shared top bar styles, loaded first on every page.
            "/apple-tokens.css": ("apple-tokens.css", "text/css; charset=utf-8"),
            # Shared top bar, used by every page.
            "/nav.js": ("nav.js", "text/javascript; charset=utf-8"),
            "/nav.css": ("nav.css", "text/css; charset=utf-8"),
            # Model scoreboard (read-only). Always on, no feature flag.
            "/scoreboard": ("scoreboard.html", "text/html; charset=utf-8"),
            "/scoreboard.js": ("scoreboard.js", "text/javascript; charset=utf-8"),
            "/scoreboard.css": ("scoreboard.css", "text/css; charset=utf-8"),
            "/scoreboard-sort.js": ("scoreboard-sort.js", "text/javascript; charset=utf-8"),
            # Hustle tab (side-project tracker). Always on, no feature flag.
            "/hustle": ("hustle.html", "text/html; charset=utf-8"),
            "/hustle.js": ("hustle.js", "text/javascript; charset=utf-8"),
            "/hustle.css": ("hustle.css", "text/css; charset=utf-8"),
            "/hustle-sort.js": ("hustle-sort.js", "text/javascript; charset=utf-8"),
        }
        if planner.enabled(self.server.context.home):
            files.update({
                "/plan": ("plan.html", "text/html; charset=utf-8"),
                "/plan.js": ("plan.js", "text/javascript; charset=utf-8"),
                "/plan.css": ("plan.css", "text/css; charset=utf-8"),
            })
        item = files.get(path)
        if item is None:
            return False
        filename, content_type = item
        body = (db.APP_ROOT / "static" / filename).read_bytes()
        if filename.endswith(".html"):
            version = _asset_version()
            text = body.decode("utf-8")
            session = self.server.context.browser_token
            text = text.replace("<head>", f'<head><meta name="session" content="{session}">', 1)
            home = self.server.context.home
            features = {"planner"} if planner.enabled(home) else set()
            text = text.replace(TOPBAR_PLACEHOLDER, render_topbar(path, features), 1)
            for asset in ASSET_NAMES:
                if asset.endswith(".css"):
                    text = text.replace(f'href="/{asset}"', f'href="/{asset}?v={version}"')
                else:
                    text = text.replace(f'src="/{asset}"', f'src="/{asset}?v={version}"')
            body = text.encode("utf-8")
        self._send_bytes(200, body, content_type)
        return True

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        if not self._local_access():
            return
        try:
            self.server.context.maintenance()
            path = urllib.parse.urlparse(self.path).path
            if path == "/api/today":
                conn = self.server.context.connection()
                try:
                    self._json(200, db.today_snapshot(conn))
                finally:
                    conn.close()
                return
            if path == "/api/later":
                conn = self.server.context.connection()
                try:
                    self._json(200, {"tasks": db.later_tasks(conn)})
                finally:
                    conn.close()
                return
            if path == "/api/tasks/search":
                query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                q = (query.get("q") or [""])[0]
                limit_text = (query.get("limit") or [None])[0]
                limit = 20
                if limit_text is not None:
                    try:
                        limit = int(limit_text)
                    except ValueError:
                        limit = 20
                conn = self.server.context.connection()
                try:
                    results = db.search_tasks(conn, q, limit)
                finally:
                    conn.close()
                self._json(200, {"query": q, "results": results, "count": len(results)})
                return
            subtask_list_match = SUBTASK_LIST_ROUTE.fullmatch(path)
            if subtask_list_match:
                self._subtasks_list(int(subtask_list_match.group(1)))
                return
            detail_match = TASK_DETAIL_ROUTE.fullmatch(path)
            if detail_match:
                conn = self.server.context.connection()
                try:
                    try:
                        task = db.get_task(conn, int(detail_match.group(1)))
                    except db.TaskNotFoundError:
                        self._error(404, "Task not found.")
                        return
                    self._json(200, {"task": task})
                finally:
                    conn.close()
                return
            if path == "/api/unparsed":
                conn = self.server.context.connection()
                try:
                    self._json(200, {"items": db.unparsed_items(conn)})
                finally:
                    conn.close()
                return
            if path == "/api/categories":
                conn = self.server.context.connection()
                try:
                    self._json(200, {"categories": db.list_categories(conn)})
                finally:
                    conn.close()
                return
            if path == "/api/export":
                conn = self.server.context.connection()
                try:
                    self._json(200, export.build_summary(conn))
                finally:
                    conn.close()
                return
            if path == "/api/planner" or path == "/api/planner/marks":
                if not self._planner_ready():
                    return
                query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                day = (query.get("date") or [None])[0]
                week_text = (query.get("week") or [None])[0]
                conn = self.server.context.connection()
                try:
                    try:
                        if path == "/api/planner":
                            if week_text is not None and not week_text.isdigit():
                                raise db.ValidationError("week must be 1 to 13")
                            payload = planner.state(conn, day, int(week_text) if week_text else None)
                        else:
                            payload = planner.list_marks(conn, planner._date(day, "date") if day else planner.today())
                    except db.ValidationError as exc:
                        self._error(400, str(exc))
                        return
                    self._json(200, payload)
                finally:
                    conn.close()
                return
            if path == "/api/scoreboard":
                # Model scoreboard (read-only). Reads data.json from GAIL_HOME or the bundled example.
                try:
                    self._json(200, scoreboard.build_payload())
                except scoreboard.ScoreboardError as exc:
                    self._error(exc.status, exc.message)
                return
            if path == "/api/hustles" or path.startswith("/api/hustles/"):
                if not self._hustle_ready():
                    return
                conn = self.server.context.connection()
                try:
                    if path == "/api/hustles":
                        self._json(200, hustle.list_hustles(conn))
                    else:
                        match = HUSTLE_ROUTE.fullmatch(path)
                        if not match:
                            self._error(404, "Not found.")
                        else:
                            self._json(200, hustle.get_hustle(conn, int(match.group(1))))
                except hustle.HustleError as exc:
                    self._error(exc.status, exc.message)
                finally:
                    conn.close()
                return
            if path in {"/health", "/api/health"}:
                self._json(200, {"ok": True, "service": "The Get After It List"})
                return
            # Preserve path parameters for exact static matching. Only strip the query.
            if self._static(self.path.partition("?")[0]):
                return
            self._error(404, "Not found.")
        except Exception:
            self.server.context.log("GET request failed")
            self._error(500, "Request failed.")

    def do_POST(self) -> None:
        if not self._local_access():
            return
        if not write_request_allowed(self.headers, self._allowed_origins()):
            self.close_connection = True
            self._error(403, "Local JSON write header required.")
            return
        try:
            self.server.context.maintenance()
            path = urllib.parse.urlparse(self.path).path
            payload = self._read_json()
            if path == "/api/tasks":
                self._create_task(payload)
                return
            if path == "/api/intake":
                name = intake.write_intake_file(
                    payload.get("text"), payload.get("source", "local"), self.server.context.home
                )
                self._json(201, {"name": name})
                return
            if path.startswith("/api/planner/") or path == "/api/planner":
                self._planner_post(path, payload)
                return
            if path == "/api/tasks/reorder":
                self._reorder(payload)
                return
            if path == "/api/categories/rename":
                if set(payload) != {"from", "to"}:
                    raise db.ValidationError("from and to are required")
                with self.server.context.lock:
                    conn = self.server.context.connection()
                    try:
                        count = db.rename_category(conn, payload["from"], payload["to"])
                        export.write_exports(self.server.context.home, conn=conn)
                    finally:
                        conn.close()
                self._json(200, {"renamed": count})
                return
            subtask_reorder_match = SUBTASK_REORDER_ROUTE.fullmatch(path)
            if subtask_reorder_match:
                self._subtasks_reorder(int(subtask_reorder_match.group(1)), payload)
                return
            subtask_list_match = SUBTASK_LIST_ROUTE.fullmatch(path)
            if subtask_list_match:
                self._subtasks_create(int(subtask_list_match.group(1)), payload)
                return
            subtask_action_match = SUBTASK_ACTION_ROUTE.fullmatch(path)
            if subtask_action_match:
                self._subtask_action(int(subtask_action_match.group(1)), subtask_action_match.group(2), payload)
                return
            if path == "/api/hustles":
                if not self._hustle_ready():
                    return
                self._hustle_write(hustle.create_hustle, payload, 201)
                return
            if path == "/api/hustles/reorder":
                if not self._hustle_ready():
                    return
                self._hustle_write(hustle.reorder, payload, 200)
                return
            if path == "/api/hustles/sort":
                if not self._hustle_ready():
                    return
                self._hustle_write(hustle.set_sort_mode, payload, 200)
                return
            hustle_notes_match = HUSTLE_NOTES_ROUTE.fullmatch(path)
            if hustle_notes_match:
                if not self._hustle_ready():
                    return
                self._hustle_write(hustle.set_notes, payload, 200, int(hustle_notes_match.group(1)))
                return
            hustle_match = HUSTLE_ROUTE.fullmatch(path)
            if hustle_match:
                if not self._hustle_ready():
                    return
                self._hustle_write(hustle.update_hustle, payload, 200, int(hustle_match.group(1)))
                return
            task_match = TASK_ACTION.fullmatch(path)
            if task_match:
                self._task_action(int(task_match.group(1)), task_match.group(2), payload)
                return
            unparsed_match = UNPARSED_ACTION.fullmatch(path)
            if unparsed_match:
                self._unparsed_action(int(unparsed_match.group(1)), unparsed_match.group(2), payload)
                return
            self._error(404, "Not found.")
        except db.TaskNotFoundError:
            self._error(404, "Task not found.")
        except db.ValidationError as exc:
            self._error(400, str(exc))
        except hustle.HustleError as exc:
            self._error(exc.status, exc.message)
        except (KeyError, TypeError, ValueError):
            self._error(400, "Invalid request.")
        except Exception:
            self.server.context.log("POST request failed")
            self._error(500, "Request failed.")

    def do_PATCH(self) -> None:
        if not self._local_access():
            return
        if not write_request_allowed(self.headers, self._allowed_origins()):
            self.close_connection = True
            self._error(403, "Local JSON write header required.")
            return
        try:
            self.server.context.maintenance()
            path = urllib.parse.urlparse(self.path).path
            hustle_match = HUSTLE_ROUTE.fullmatch(path)
            if not hustle_match:
                self._error(404, "Not found.")
                return
            if not self._hustle_ready():
                return
            payload = self._read_json()
            self._hustle_write(hustle.update_hustle, payload, 200, int(hustle_match.group(1)))
        except db.TaskNotFoundError:
            self._error(404, "Task not found.")
        except db.ValidationError as exc:
            self._error(400, str(exc))
        except hustle.HustleError as exc:
            self._error(exc.status, exc.message)
        except (KeyError, TypeError, ValueError):
            self._error(400, "Invalid request.")
        except Exception:
            self.server.context.log("PATCH request failed")
            self._error(500, "Request failed.")

    def _hustle_ready(self) -> bool:
        context = self.server.context
        if not getattr(context, "hustle_schema_ready", False):
            with context.lock:
                conn = context.connection()
                try:
                    hustle.ensure_schema(conn)
                finally:
                    conn.close()
            context.hustle_schema_ready = True
        return True

    def _hustle_write(self, action: Any, payload: dict[str, Any], status: int, hustle_id: int | None = None) -> None:
        with self.server.context.lock:
            conn = self.server.context.connection()
            try:
                if hustle_id is None:
                    result = action(conn, payload)
                else:
                    result = action(conn, hustle_id, payload)
            finally:
                conn.close()
        self._json(status, result)

    def _planner_ready(self) -> bool:
        context = self.server.context
        if not planner.enabled(context.home):
            self._error(404, "Not found.")
            return False
        if not getattr(context, "planner_schema_ready", False):
            with context.lock:
                conn = context.connection()
                try:
                    planner.ensure_schema(conn)
                finally:
                    conn.close()
            context.planner_schema_ready = True
        return True

    def _planner_post(self, path: str, payload: dict[str, Any]) -> None:
        if not self._planner_ready():
            return
        simple = {
            "/api/planner/quarter": planner.set_quarter,
            "/api/planner/goals": planner.create_goal,
            "/api/planner/week": planner.set_week,
            "/api/planner/week/targets": planner.create_week_target,
            "/api/planner/day": planner.set_day,
            "/api/planner/links": planner.set_link,
        }
        # The page sends its view as ?date=&week= so the returned state matches what is on screen.
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        state_day = (query.get("date") or [None])[0]
        if state_day is None and isinstance(payload.get("date"), str):
            state_day = payload.get("date")
        week_text = (query.get("week") or [None])[0]
        state_week = int(week_text) if week_text and week_text.isdigit() and 1 <= int(week_text) <= 13 else None
        if state_week is None:
            wn = payload.get("week_number")
            if isinstance(wn, int) and not isinstance(wn, bool) and 1 <= wn <= 13:
                state_week = wn
        with self.server.context.lock:
            conn = self.server.context.connection()
            try:
                try:
                    label = None
                    if path in simple:
                        undo_id = simple[path](conn, payload)
                    elif path == "/api/planner/undo":
                        if set(payload) - {"undo_id"}:
                            raise planner.PlannerError("unknown field")
                        wanted = payload.get("undo_id")
                        if wanted is not None:
                            wanted = planner._int(wanted, "undo_id", 1, 2**62)
                        label = planner.undo(conn, wanted)
                        undo_id = None
                    else:
                        match = PLANNER_ROUTE.fullmatch(path)
                        if match is None:
                            self._error(404, "Not found.")
                            return
                        kind, ident, verb = match.group(1), int(match.group(2)), match.group(3)
                        if kind == "goals" and verb is None:
                            undo_id = planner.update_goal(conn, ident, payload)
                        elif kind == "goals" and verb == "delete" and not payload:
                            undo_id = planner.delete_goal(conn, ident)
                        elif kind == "week/targets" and verb is None:
                            undo_id = planner.update_week_target(conn, ident, payload)
                        elif kind == "week/targets" and verb == "delete" and not payload:
                            undo_id = planner.delete_week_target(conn, ident)
                        elif kind == "day/targets" and verb is None:
                            undo_id = planner.set_day_target(conn, ident, payload)
                        elif kind == "day/targets" and verb == "clear":
                            undo_id = planner.clear_day_target(conn, ident, payload)
                        elif kind == "links" and verb == "delete" and not payload:
                            undo_id = planner.delete_link(conn, ident)
                        else:
                            self._error(404, "Not found.")
                            return
                except planner.PlannerConflict as exc:
                    self._error(409, exc.message)
                    return
                if label is None and undo_id is not None:
                    row = conn.execute("SELECT label FROM planner_undo WHERE id = ?", (undo_id,)).fetchone()
                    label = row["label"] if row else None
                export.write_exports(self.server.context.home, conn=conn)
                try:
                    view = planner.state(conn, state_day, state_week)
                except db.ValidationError:
                    view = planner.state(conn)
                body = {"undo_id": undo_id, "label": label, "state": view}
            finally:
                conn.close()
        self._json(200, body)

    def _create_task(self, payload: dict[str, Any]) -> None:
        allowed = {"title", "must_do", "due_date", "notes", "later", "list_group"}
        if set(payload) - allowed:
            raise db.ValidationError("request contains unknown fields")
        with self.server.context.lock:
            conn = self.server.context.connection()
            try:
                task, conflict = db.create_task(
                    conn,
                    payload.get("title"),
                    notes=payload.get("notes"),
                    due_date=payload.get("due_date"),
                    must_do=payload.get("must_do", False),
                    later=payload.get("later", False),
                    list_group=payload.get("list_group"),
                )
                export.write_exports(self.server.context.home, conn=conn)
            finally:
                conn.close()
        if conflict:
            self._json(409, {"message": "Close one to add.", "task": task})
        else:
            self._json(201, {"task": task})

    def _task_action(self, task_id: int, action: str, payload: dict[str, Any]) -> None:
        conflict = False
        undo_id = None
        with self.server.context.lock:
            conn = self.server.context.connection()
            try:
                if action == "undo":
                    task = db.undo_action(conn, task_id, payload.get("undo_id"))
                    export.write_exports(self.server.context.home, conn=conn)
                    self._json(200, {"task": task, "undone": True})
                    return
                if action == "notes":
                    if set(payload) != {"notes"}:
                        raise db.ValidationError("notes is required")
                    task = db.set_notes(conn, task_id, payload["notes"])
                    export.write_exports(self.server.context.home, conn=conn)
                    self._json(200, {"task": task})
                    return
                if action == "rename":
                    if set(payload) != {"title"}:
                        raise db.ValidationError("title is required")
                    task = db.rename_task(conn, task_id, payload["title"])
                    export.write_exports(self.server.context.home, conn=conn)
                    self._json(200, {"task": task})
                    return
                if action == "group":
                    if set(payload) != {"list_group"}:
                        raise db.ValidationError("list_group is required")
                    task = db.set_list_group(conn, task_id, payload["list_group"])
                    export.write_exports(self.server.context.home, conn=conn)
                    self._json(200, {"task": task})
                    return
                before = db.get_task(conn, task_id)
                if action == "complete":
                    task = db.complete_task(conn, task_id)
                elif action == "reopen":
                    task, conflict = db.reopen_task(conn, task_id)
                elif action == "drop":
                    task = db.drop_task(conn, task_id)
                elif action == "later":
                    task = db.move_later(conn, task_id)
                elif action == "today":
                    task, conflict = db.move_today(conn, task_id)
                else:
                    if set(payload) != {"value"}:
                        raise db.ValidationError("value is required")
                    task, conflict = db.set_task_must_do(conn, task_id, payload["value"])
                undo_id = db.record_undo(conn, action, before, task)
                export.write_exports(self.server.context.home, conn=conn)
            except db.UndoError as exc:
                self._error(exc.status, exc.message)
                return
            finally:
                conn.close()
        body: dict[str, Any] = {"task": task, "undo_id": undo_id, "action": action,
                                "label": db.UNDO_LABELS.get(action, action)}
        if conflict:
            body["message"] = "Close one to add."
            self._json(409, body)
        else:
            self._json(200, body)

    def _reorder(self, payload: dict[str, Any]) -> None:
        if set(payload) != {"ids"}:
            raise db.ValidationError("ids is required")
        with self.server.context.lock:
            conn = self.server.context.connection()
            try:
                ids = db.reorder_tasks(conn, payload["ids"])
                export.write_exports(self.server.context.home, conn=conn)
            finally:
                conn.close()
        self._json(200, {"ids": ids})

    def _unparsed_action(self, intake_id: int, action: str, payload: dict[str, Any]) -> None:
        with self.server.context.lock:
            conn = self.server.context.connection()
            try:
                item = conn.execute(
                    "SELECT id, status FROM intake WHERE id = ?", (intake_id,)
                ).fetchone()
                if item is None or item["status"] != "unparsed":
                    raise db.ValidationError("unparsed item not found")
                if action == "dismiss":
                    if payload:
                        raise db.ValidationError("dismiss request must be empty")
                    conn.execute(
                        "UPDATE intake SET status = 'parsed', model_used = 'manual', "
                        "parsed_json = ?, error = NULL WHERE id = ?",
                        (json.dumps({"dismissed": True, "tasks": []}), intake_id),
                    )
                    conn.commit()
                    created: list[dict[str, Any]] = []
                else:
                    if set(payload) != {"titles"} or not isinstance(payload["titles"], list):
                        raise db.ValidationError("titles must be a list")
                    titles = payload["titles"]
                    if not 1 <= len(titles) <= 100:
                        raise db.ValidationError("provide from 1 to 100 titles")
                    created = []
                    try:
                        for title in titles:
                            task, _conflict = db.create_task(
                                conn,
                                title,
                                source="manual-intake",
                                intake_id=intake_id,
                                commit=False,
                            )
                            created.append(task)
                        conn.execute(
                            "UPDATE intake SET status = 'parsed', model_used = 'manual', "
                            "parsed_json = ?, error = NULL WHERE id = ?",
                            (
                                json.dumps(
                                    {"tasks": [{"title": task["title"]} for task in created]},
                                    separators=(",", ":"),
                                ),
                                intake_id,
                            ),
                        )
                        conn.commit()
                    except Exception:
                        conn.rollback()
                        raise
                export.write_exports(self.server.context.home, conn=conn)
            finally:
                conn.close()
        self._json(200, {"tasks": created})

    # ---------- Subtasks ----------

    def _subtasks_list(self, task_id: int) -> None:
        conn = self.server.context.connection()
        try:
            try:
                items = db.list_subtasks(conn, task_id)
            except db.TaskNotFoundError:
                self._error(404, "Task not found.")
                return
            total, done = db.subtask_counts(conn, task_id)
            self._json(200, {"subtasks": items, "total": total, "done": done})
        finally:
            conn.close()

    def _subtasks_create(self, task_id: int, payload: dict[str, Any]) -> None:
        allowed = {"title", "owner", "due_date", "notes"}
        if set(payload) - allowed or "title" not in payload:
            raise db.ValidationError("title is required")
        with self.server.context.lock:
            conn = self.server.context.connection()
            try:
                try:
                    subtask = db.create_subtask(
                        conn,
                        task_id,
                        payload.get("title"),
                        owner=payload.get("owner"),
                        due_date=payload.get("due_date"),
                        notes=payload.get("notes"),
                    )
                except db.TaskNotFoundError:
                    self._error(404, "Task not found.")
                    return
            finally:
                conn.close()
        self._json(201, {"subtask": subtask})

    def _subtasks_reorder(self, task_id: int, payload: dict[str, Any]) -> None:
        if set(payload) != {"ids"}:
            raise db.ValidationError("ids is required")
        with self.server.context.lock:
            conn = self.server.context.connection()
            try:
                try:
                    ids = db.reorder_subtasks(conn, task_id, payload["ids"])
                except db.TaskNotFoundError:
                    self._error(404, "Task not found.")
                    return
            finally:
                conn.close()
        self._json(200, {"ids": ids})

    def _subtask_action(self, subtask_id: int, action: str, payload: dict[str, Any]) -> None:
        with self.server.context.lock:
            conn = self.server.context.connection()
            try:
                try:
                    if action == "update":
                        subtask = db.update_subtask(conn, subtask_id, payload)
                        body: dict[str, Any] = {"subtask": subtask}
                    elif action == "delete":
                        if payload:
                            raise db.ValidationError("delete request must be empty")
                        subtask = db.delete_subtask(conn, subtask_id)
                        body = {"subtask": subtask}
                    elif action == "restore":
                        if payload:
                            raise db.ValidationError("restore request must be empty")
                        subtask = db.restore_subtask(conn, subtask_id)
                        body = {"subtask": subtask}
                    else:
                        if payload:
                            raise db.ValidationError("promote request must be empty")
                        subtask, new_task = db.promote_subtask(conn, subtask_id)
                        body = {"subtask": subtask, "task": new_task}
                        export.write_exports(self.server.context.home, conn=conn)
                except db.TaskNotFoundError:
                    self._error(404, "Subtask not found.")
                    return
            finally:
                conn.close()
        self._json(200, body)


ASSET_NAMES = (
    "app.js", "app.css", "plan.js", "plan.css", "nav.js", "nav.css", "apple-tokens.css",
    "scoreboard-sort.js", "scoreboard.js", "scoreboard.css",
    "hustle-sort.js", "hustle.js", "hustle.css",
)

# The one inline script allowed by the Content-Security-Policy. Every page carries this exact
# text in <head>, so the saved theme is applied before the first paint (no flash).
THEME_BOOT_SCRIPT = (
    '(function(){try{var t=localStorage.getItem("gai-theme");'
    'if(t==="light"||t==="dark")document.documentElement.setAttribute("data-theme",t);}catch(e){}})();'
)
THEME_BOOT_HASH = "sha256-" + base64.b64encode(hashlib.sha256(THEME_BOOT_SCRIPT.encode("utf-8")).digest()).decode("ascii")

# Shared top bar. One source of truth: every page holds TOPBAR_PLACEHOLDER as the first thing
# in <body>, and the server swaps in this markup (the header, then the tab nav) with the
# current tab marked.
APP_NAME = "The Get After It List"
TOPBAR_PLACEHOLDER = "<!--APP_TOPBAR-->"
# (id, label, href, feature flag or None)
TOPBAR_TABS = (
    ("today", "Today", "/", None),
    ("plan", "Plan", "/plan", "planner"),
    ("hustle", "Hustle", "/hustle", None),
    ("scoreboard", "Scoreboard", "/scoreboard", None),
)
TOPBAR_ACTIVE = {
    "/": "today", "/index.html": "today", "/plan": "plan", "/hustle": "hustle",
    "/scoreboard": "scoreboard",
}
_THEME_ICON = (
    '<svg class="theme-icon" aria-hidden="true" viewBox="0 0 24 24" focusable="false" fill="none" '
    'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<g data-mode="system"><circle cx="12" cy="12" r="8"/>'
    '<path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor" stroke="none"/></g>'
    '<g data-mode="light"><circle cx="12" cy="12" r="4"/>'
    '<path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M5.6 18.4 7 17M17 7l1.4-1.4"/></g>'
    '<g data-mode="dark"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/></g>'
    "</svg>"
)
# Tab icons for the phone bottom bar: 20px, one color (currentColor), inline SVG, no network.
# nav.css hides them from 720px up, where the tabs are text only.
_TAB_ICON_OPEN = (
    '<svg class="app-tab-icon" aria-hidden="true" viewBox="0 0 24 24" focusable="false" fill="none" '
    'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
)
_TAB_ICONS = {
    "today": '<circle cx="12" cy="12" r="8.5"/><path d="m8.4 12.3 2.5 2.5 4.7-5.2"/>',
    "scoreboard": '<path d="M5 20v-6M12 20V4.5M19 20V10"/>',
    "plan": '<rect x="4" y="5.5" width="16" height="14.5" rx="2.5"/><path d="M4 10.5h16M8.5 3.5v4M15.5 3.5v4"/>',
    "hustle": '<path d="M13 3 5.5 13.5H11L10 21l8.5-10.5H13z"/>',
}


def render_topbar(path: str, features: set[str] | frozenset[str] | None = None, now: Any = None) -> str:
    """The persistent top bar and its tab nav. Tabs behind a feature flag that is off are left out."""
    features = {"planner"} if features is None else set(features)
    active = TOPBAR_ACTIVE.get(path, "")
    stamp = (now or db.utc_now()).astimezone(db.EASTERN)
    date_text = f"{stamp.strftime('%a')}, {stamp.strftime('%b')} {stamp.day}"
    links = []
    for tab_id, label, href, flag in TOPBAR_TABS:
        if flag and flag not in features:
            continue
        current = ' aria-current="page"' if tab_id == active else ""
        links.append(
            f'<a class="app-tab" href="{href}" data-tab="{tab_id}"{current}>'
            f"{_TAB_ICON_OPEN}{_TAB_ICONS[tab_id]}</svg>"
            f'<span class="app-tab-label">{label}</span></a>'
        )
    # Two siblings: the header, then the tab nav as a direct child of <body>. The header uses
    # backdrop-filter, which would trap a position: fixed child, and on phones the nav is the
    # fixed bottom tab bar. From 720px up, nav.css draws the same nav inside the bar.
    return (
        '<header class="app-topbar hairline-b">'
        f'<span class="app-topbar-name">{APP_NAME}</span>'
        '<div class="app-topbar-end">'
        f'<span class="app-topbar-date num" id="app-topbar-date">{date_text}</span>'
        '<button type="button" class="theme-toggle" id="theme-toggle" data-mode="system" '
        'aria-label="Appearance: System" title="Appearance: System">'
        f"{_THEME_ICON}</button>"
        "</div></header>"
        f'<nav class="app-tabs" aria-label="App sections">{"".join(links)}</nav>'
    )


def _asset_version() -> str:
    digest = hashlib.sha256()
    root = db.APP_ROOT / "static"
    for name in ASSET_NAMES:
        path = root / name
        if path.exists():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def _port_from_config(config: dict[str, Any]) -> int:
    value = os.environ.get("GAIL_PORT")
    if value is None:
        return int(config["port"])
    try:
        port = int(value)
    except ValueError as exc:
        raise SystemExit("GAIL_PORT must be an integer from 1 to 65535") from exc
    if not 1 <= port <= 65535:
        raise SystemExit("GAIL_PORT must be an integer from 1 to 65535")
    return port


def _verify_host(config: dict[str, Any]) -> None:
    requested = os.environ.get("GAIL_HOST", HOST)
    configured = config.get("host", HOST)
    if requested != HOST or configured != HOST:
        raise SystemExit("The server host must be 127.0.0.1")


def run_once(context: AppContext) -> int:
    context.startup()
    counts = intake.scan_once(context.home, context.config)
    context.maintenance()
    context.write_export()
    print(
        f"One pass complete: parsed={counts['parsed']} unparsed={counts['unparsed']}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The Get After It List")
    parser.add_argument("--once", action="store_true", help="run one maintenance pass and exit")
    arguments = parser.parse_args(argv)
    home = db.ensure_runtime()
    config = intake.load_config(home)
    _verify_host(config)
    port = _port_from_config(config)
    context = AppContext(home, config)
    if arguments.once:
        return run_once(context)
    context.startup()
    server = GailServer((HOST, port), context)
    ticker = RolloverTicker(context)
    watcher = intake.InboxWatcher(home, config, context.stop_event, context.write_export)
    ticker.start()
    watcher.start()
    print(f"The Get After It List is running at http://{HOST}:{port}")
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        context.stop_event.set()
        server.server_close()
        ticker.join(timeout=2)
        watcher.join(timeout=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
