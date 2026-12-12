"""13-week planner (quarter, week, day) for The Get After It List.

Additive only: every table is new and prefixed planner_. Nothing here alters
the tasks table except through db.complete_task / db.reopen_task, which run
only when a linked daily Target is checked or unchecked on purpose.
Feature flag: a file named planner.enabled in the runtime home, or GAIL_PLANNER=1.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import db

WEEKS = 13
MAX_GOALS = 3
SLOTS = (1, 2, 3)
MAX_TEXT = 500
MAX_LONG = 4000
MAX_MILESTONES = 12
MAX_WEEK_TARGETS = 12
MAX_BLOCKS = 16
UNDO_KEEP = 200
BLOCK_RE = re.compile(r"^([01]\d|2[0-3]):(00|30)$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS planner_quarters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT,
    start_date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);
CREATE TABLE IF NOT EXISTS planner_goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quarter_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    why TEXT,
    milestones_json TEXT NOT NULL DEFAULT '[]',
    roadmap TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    FOREIGN KEY (quarter_id) REFERENCES planner_quarters(id)
);
CREATE TABLE IF NOT EXISTS planner_weeks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quarter_id INTEGER NOT NULL,
    week_number INTEGER NOT NULL CHECK (week_number BETWEEN 1 AND 13),
    preview TEXT,
    review_wins TEXT,
    review_lessons TEXT,
    review_improve TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (quarter_id, week_number),
    FOREIGN KEY (quarter_id) REFERENCES planner_quarters(id)
);
CREATE TABLE IF NOT EXISTS planner_week_targets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    week_id INTEGER NOT NULL,
    goal_id INTEGER,
    text TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    deleted_at TEXT,
    FOREIGN KEY (week_id) REFERENCES planner_weeks(id)
);
CREATE TABLE IF NOT EXISTS planner_days (
    day TEXT PRIMARY KEY,
    grateful TEXT,
    goal TEXT,
    great TEXT,
    ref_wins TEXT,
    ref_lessons TEXT,
    ref_improve TEXT,
    morning_done_at TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS planner_day_targets (
    day TEXT NOT NULL,
    slot INTEGER NOT NULL CHECK (slot BETWEEN 1 AND 3),
    text TEXT,
    task_id INTEGER,
    goal_id INTEGER,
    week_target_id INTEGER,
    done INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
    blocks_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (day, slot)
);
CREATE TABLE IF NOT EXISTS planner_links (
    task_id INTEGER PRIMARY KEY,
    goal_id INTEGER,
    week_target_id INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS planner_undo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label TEXT NOT NULL,
    before_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    used_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_planner_goals_quarter ON planner_goals(quarter_id, deleted_at, position);
CREATE INDEX IF NOT EXISTS idx_planner_wt_week ON planner_week_targets(week_id, deleted_at, position);
"""

# table -> primary key columns, used by snapshot/restore for undo
KEYS: dict[str, tuple[str, ...]] = {
    "planner_quarters": ("id",),
    "planner_goals": ("id",),
    "planner_weeks": ("id",),
    "planner_week_targets": ("id",),
    "planner_days": ("day",),
    "planner_day_targets": ("day", "slot"),
    "planner_links": ("task_id",),
}


class PlannerError(db.ValidationError):
    pass


class PlannerConflict(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def enabled(home: Path | str) -> bool:
    if os.environ.get("GAIL_PLANNER") == "1":
        return True
    return (Path(home) / "planner.enabled").exists()


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


# ---------- validation helpers ----------

def _text(value: Any, field: str, limit: int = MAX_TEXT, allow_empty: bool = True) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise PlannerError(f"{field} must be text")
    cleaned = value.replace("\r\n", "\n").strip()
    if len(cleaned) > limit:
        raise PlannerError(f"{field} must be at most {limit} characters")
    if not cleaned:
        if not allow_empty:
            raise PlannerError(f"{field} is required")
        return None
    return cleaned


def _bool(value: Any, field: str) -> bool:
    if not isinstance(value, bool):
        raise PlannerError(f"{field} must be true or false")
    return value


def _int(value: Any, field: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise PlannerError(f"{field} must be an integer from {low} to {high}")
    return value


def _date(value: Any, field: str) -> str:
    result = db._validate_date(value, field)
    assert result is not None
    return result


def _only(payload: dict[str, Any], allowed: set[str]) -> None:
    extra = set(payload) - allowed
    if extra:
        raise PlannerError("unknown field: " + ", ".join(sorted(extra)))


def _milestones(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > MAX_MILESTONES:
        raise PlannerError(f"milestones must be a list of at most {MAX_MILESTONES}")
    result = []
    for item in value:
        if isinstance(item, str):
            item = {"text": item, "done": False}
        if not isinstance(item, dict) or set(item) - {"text", "done"}:
            raise PlannerError("each milestone needs text and optional done")
        text = _text(item.get("text"), "milestone text", allow_empty=False)
        done = _bool(item.get("done", False), "milestone done")
        result.append({"text": text, "done": done})
    return result


def _blocks(value: Any) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_BLOCKS:
        raise PlannerError(f"time_blocks must be a list of at most {MAX_BLOCKS}")
    seen: list[str] = []
    for item in value:
        if not isinstance(item, str) or not BLOCK_RE.fullmatch(item):
            raise PlannerError("each time block must be HH:00 or HH:30")
        if item not in seen:
            seen.append(item)
    return sorted(seen)


def _now() -> str:
    return db.utc_timestamp(db.utc_now())


def today() -> str:
    return db.today_string(db.utc_now())


# ---------- undo (snapshot of rows touched by one write) ----------

class Recorder:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.rows: dict[tuple[str, tuple[Any, ...]], dict[str, Any] | None] = {}
        self.tasks: dict[int, str] = {}

    def row(self, table: str, key: tuple[Any, ...]) -> None:
        if (table, key) in self.rows:
            return
        cols = KEYS[table]
        where = " AND ".join(f"{c} = ?" for c in cols)
        found = self.conn.execute(f"SELECT * FROM {table} WHERE {where}", key).fetchone()
        self.rows[(table, key)] = dict(found) if found else None

    def created(self, table: str, key: tuple[Any, ...]) -> None:
        self.rows.setdefault((table, key), None)

    def task(self, task_id: int, status: str) -> None:
        self.tasks.setdefault(task_id, status)

    def save(self, label: str, merge: bool = False) -> int:
        if merge:
            merged = self._merge(label)
            if merged is not None:
                return merged
        payload = {
            "rows": [
                {"table": table, "key": list(key), "row": row}
                for (table, key), row in self.rows.items()
            ],
            "tasks": [{"id": tid, "status": status} for tid, status in self.tasks.items()],
        }
        cur = self.conn.execute(
            "INSERT INTO planner_undo(label, before_json, created_at) VALUES (?, ?, ?)",
            (label, json.dumps(payload, separators=(",", ":")), _now()),
        )
        undo_id = int(cur.lastrowid)
        self.conn.execute(
            "DELETE FROM planner_undo WHERE id <= ?", (undo_id - UNDO_KEEP,)
        )
        return undo_id


    def _merge(self, label: str) -> int | None:
        """Fold this save into the newest undo row if it is the same text edit within 2 minutes."""
        if self.tasks:
            return None
        latest = self.conn.execute(
            "SELECT * FROM planner_undo WHERE used_at IS NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if latest is None or latest["label"] != label:
            return None
        try:
            age = (db.utc_now() - db._parse_timestamp(latest["created_at"])).total_seconds()
        except Exception:
            return None
        if age > 120:
            return None
        before = json.loads(latest["before_json"])
        old_keys = sorted((r["table"], tuple(r["key"])) for r in before.get("rows", []))
        new_keys = sorted((table, tuple(key)) for (table, key) in self.rows)
        if old_keys != new_keys or before.get("tasks"):
            return None
        self.conn.execute("UPDATE planner_undo SET created_at = ? WHERE id = ?", (_now(), latest["id"]))
        return int(latest["id"])


def undo(conn: sqlite3.Connection, undo_id: int | None = None) -> str:
    latest = conn.execute(
        "SELECT * FROM planner_undo WHERE used_at IS NULL ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if latest is None:
        raise PlannerConflict("Nothing to undo.")
    if undo_id is not None and int(latest["id"]) != undo_id:
        raise PlannerConflict("Only the latest planner change can be undone.")
    payload = json.loads(latest["before_json"])
    try:
        for item in payload["rows"]:
            table = item["table"]
            if table not in KEYS:
                continue
            cols = KEYS[table]
            key = tuple(item["key"])
            where = " AND ".join(f"{c} = ?" for c in cols)
            conn.execute(f"DELETE FROM {table} WHERE {where}", key)
            row = item["row"]
            if row is not None:
                names = list(row)
                marks = ", ".join("?" for _ in names)
                conn.execute(
                    f"INSERT INTO {table} ({', '.join(names)}) VALUES ({marks})",
                    [row[n] for n in names],
                )
        conn.execute("UPDATE planner_undo SET used_at = ? WHERE id = ?", (_now(), latest["id"]))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    for task in payload.get("tasks", []):
        try:
            current = db.get_task(conn, int(task["id"]))
        except db.TaskNotFoundError:
            continue
        if task["status"] == "open" and current["status"] == "done":
            db.reopen_task(conn, current["id"])
        elif task["status"] == "done" and current["status"] == "open":
            db.complete_task(conn, current["id"])
    return str(latest["label"])


# ---------- quarter / week math ----------

def current_quarter(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM planner_quarters WHERE archived_at IS NULL ORDER BY id DESC LIMIT 1"
    ).fetchone()


def week_number_for(start: str, day: str) -> int:
    """1..13 inside the quarter, 0 before it starts, 14 after it ends."""
    delta = (date.fromisoformat(day) - date.fromisoformat(start)).days
    if delta < 0:
        return 0
    return min(delta // 7 + 1, WEEKS + 1)


def week_bounds(start: str, week: int) -> tuple[str, str]:
    first = date.fromisoformat(start) + timedelta(days=7 * (week - 1))
    return first.isoformat(), (first + timedelta(days=6)).isoformat()


def _require_quarter(conn: sqlite3.Connection) -> sqlite3.Row:
    quarter = current_quarter(conn)
    if quarter is None:
        raise PlannerError("Set up your quarter first.")
    return quarter


def _week_row(conn: sqlite3.Connection, quarter_id: int, week: int, rec: Recorder | None) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM planner_weeks WHERE quarter_id = ? AND week_number = ?", (quarter_id, week)
    ).fetchone()
    if row is not None:
        return row
    cur = conn.execute(
        "INSERT INTO planner_weeks(quarter_id, week_number, updated_at) VALUES (?, ?, ?)",
        (quarter_id, week, _now()),
    )
    if rec is not None:
        rec.created("planner_weeks", (int(cur.lastrowid),))
    return conn.execute("SELECT * FROM planner_weeks WHERE id = ?", (cur.lastrowid,)).fetchone()


def _resolve_week(conn: sqlite3.Connection, payload: dict[str, Any]) -> tuple[sqlite3.Row, int]:
    quarter = _require_quarter(conn)
    if "week_number" in payload and payload["week_number"] is not None:
        week = _int(payload["week_number"], "week_number", 1, WEEKS)
    else:
        week = week_number_for(quarter["start_date"], today())
        if not 1 <= week <= WEEKS:
            raise PlannerError("Today is outside the quarter. Pick a week.")
    return quarter, week


# ---------- state ----------

def _task_brief(conn: sqlite3.Connection, task_id: int | None) -> dict[str, Any] | None:
    if task_id is None:
        return None
    row = conn.execute(
        "SELECT id, title, status, must_do FROM tasks WHERE id = ?", (task_id,)
    ).fetchone()
    if row is None:
        return None
    return {"id": int(row["id"]), "title": row["title"], "status": row["status"],
            "must_do": bool(row["must_do"])}


def _linked_items(conn: sqlite3.Connection, column: str, value: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        f"SELECT t.id, t.title, t.status, t.must_do FROM planner_links l JOIN tasks t ON t.id = l.task_id "
        f"WHERE l.{column} = ? AND t.status != 'dropped' ORDER BY t.status = 'done', t.sort_order, t.id",
        (value,),
    ).fetchall()
    return [{"id": int(r["id"]), "title": r["title"], "status": r["status"],
             "must_do": bool(r["must_do"])} for r in rows]


def _progress(done: int, total: int) -> int:
    return round(100 * done / total) if total else 0


def state(conn: sqlite3.Connection, day: str | None = None, week: int | None = None) -> dict[str, Any]:
    day = _date(day, "date") if day else today()
    if week is not None:
        week = _int(week, "week", 1, WEEKS)
    now_day = today()
    quarter = current_quarter(conn)
    result: dict[str, Any] = {"enabled": True, "today": now_day, "date": day, "quarter": None,
                              "goals": [], "week": None, "weeks": [], "prev_week": None,
                              "hour": db.eastern_now(db.utc_now()).hour}
    goal_titles: dict[int, str] = {}
    if quarter is not None:
        start = quarter["start_date"]
        end = (date.fromisoformat(start) + timedelta(days=7 * WEEKS - 1)).isoformat()
        number = week_number_for(start, day)
        result["quarter"] = {
            "id": int(quarter["id"]), "title": quarter["title"], "start_date": start,
            "end_date": end, "week_number": number,
            "status": "upcoming" if number == 0 else ("finished" if number > WEEKS else "active"),
        }
        goals = conn.execute(
            "SELECT * FROM planner_goals WHERE quarter_id = ? AND deleted_at IS NULL "
            "ORDER BY position, id", (quarter["id"],)
        ).fetchall()
        for g in goals:
            milestones = json.loads(g["milestones_json"] or "[]")
            items = _linked_items(conn, "goal_id", int(g["id"]))
            wt_rows = conn.execute(
                "SELECT wt.id FROM planner_week_targets wt JOIN planner_weeks w ON w.id = wt.week_id "
                "WHERE wt.goal_id = ? AND wt.deleted_at IS NULL", (g["id"],)
            ).fetchall()
            for wt in wt_rows:
                for item in _linked_items(conn, "week_target_id", int(wt["id"])):
                    if all(item["id"] != existing["id"] for existing in items):
                        items.append(item)
            m_done = sum(1 for m in milestones if m["done"])
            i_done = sum(1 for i in items if i["status"] == "done")
            total = len(milestones) + len(items)
            goal_titles[int(g["id"])] = g["title"]
            result["goals"].append({
                "id": int(g["id"]), "position": int(g["position"]), "title": g["title"],
                "why": g["why"], "milestones": milestones, "roadmap": g["roadmap"], "items": items,
                "progress": {"milestones_done": m_done, "milestones_total": len(milestones),
                             "items_done": i_done, "items_total": len(items),
                             "percent": _progress(m_done + i_done, total)},
            })
        weeks = conn.execute(
            "SELECT * FROM planner_weeks WHERE quarter_id = ? ORDER BY week_number", (quarter["id"],)
        ).fetchall()
        summaries = {int(w["week_number"]): w for w in weeks}
        for n in range(1, WEEKS + 1):
            w = summaries.get(n)
            counts = (0, 0)
            if w is not None:
                c = conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(done), 0) FROM planner_week_targets "
                    "WHERE week_id = ? AND deleted_at IS NULL", (w["id"],)
                ).fetchone()
                counts = (int(c[0]), int(c[1]))
            s, e = week_bounds(start, n)
            result["weeks"].append({
                "week_number": n, "start": s, "end": e, "targets_total": counts[0],
                "targets_done": counts[1],
                "reviewed": bool(w is not None and (w["review_wins"] or w["review_lessons"] or w["review_improve"])),
            })
        if 2 <= number <= WEEKS + 1:
            result["prev_week"] = week_state(conn, int(quarter["id"]), start, number - 1, goal_titles)
        shown = week if week is not None else number
        if 1 <= shown <= WEEKS:
            result["week"] = week_state(conn, int(quarter["id"]), start, shown, goal_titles)
            result["week"]["is_current"] = shown == number
    result["day"] = day_state(conn, day, goal_titles)
    result["open_tasks"] = [
        {"id": int(r["id"]), "title": r["title"], "must_do": bool(r["must_do"]),
         "goal_id": r["goal_id"], "week_target_id": r["week_target_id"]}
        for r in conn.execute(
            "SELECT t.id, t.title, t.must_do, l.goal_id, l.week_target_id FROM tasks t "
            "LEFT JOIN planner_links l ON l.task_id = t.id WHERE t.status = 'open' "
            "ORDER BY t.must_do DESC, t.sort_order, t.position, t.id"
        ).fetchall()
    ]
    latest = conn.execute(
        "SELECT id, label FROM planner_undo WHERE used_at IS NULL ORDER BY id DESC LIMIT 1"
    ).fetchone()
    result["undo"] = {"id": int(latest["id"]), "label": latest["label"]} if latest else None
    return result


def week_state(conn: sqlite3.Connection, quarter_id: int, start: str, number: int,
               goal_titles: dict[int, str]) -> dict[str, Any]:
    w = conn.execute(
        "SELECT * FROM planner_weeks WHERE quarter_id = ? AND week_number = ?", (quarter_id, number)
    ).fetchone()
    s, e = week_bounds(start, number)
    out: dict[str, Any] = {"week_number": number, "start": s, "end": e, "preview": None,
                           "review": {"wins": None, "lessons": None, "improve": None}, "targets": []}
    if w is None:
        return out
    out["preview"] = w["preview"]
    out["review"] = {"wins": w["review_wins"], "lessons": w["review_lessons"], "improve": w["review_improve"]}
    for t in conn.execute(
        "SELECT * FROM planner_week_targets WHERE week_id = ? AND deleted_at IS NULL ORDER BY position, id",
        (w["id"],),
    ).fetchall():
        items = _linked_items(conn, "week_target_id", int(t["id"]))
        live_goal = t["goal_id"] if t["goal_id"] in goal_titles else None
        out["targets"].append({
            "id": int(t["id"]), "goal_id": live_goal, "goal_title": goal_titles.get(live_goal or -1),
            "text": t["text"], "done": bool(t["done"]), "position": int(t["position"]), "items": items,
        })
    return out


def day_state(conn: sqlite3.Connection, day: str, goal_titles: dict[int, str]) -> dict[str, Any]:
    d = conn.execute("SELECT * FROM planner_days WHERE day = ?", (day,)).fetchone()
    rows = {int(r["slot"]): r for r in conn.execute(
        "SELECT * FROM planner_day_targets WHERE day = ?", (day,)).fetchall()}
    targets = []
    for slot in SLOTS:
        r = rows.get(slot)
        if r is None:
            targets.append({"slot": slot, "text": None, "task": None, "goal_id": None, "goal_title": None,
                            "week_target_id": None, "done": False, "time_blocks": [], "empty": True})
            continue
        task = _task_brief(conn, r["task_id"])
        done = task["status"] == "done" if task else bool(r["done"])
        text = task["title"] if task else r["text"]
        live_goal = r["goal_id"] if r["goal_id"] in goal_titles else None
        targets.append({"slot": slot, "text": text, "task": task, "goal_id": live_goal,
                        "goal_title": goal_titles.get(live_goal or -1),
                        "week_target_id": r["week_target_id"], "done": done,
                        "time_blocks": json.loads(r["blocks_json"] or "[]"),
                        "empty": not text})
    return {
        "date": day,
        "grateful": d["grateful"] if d else None,
        "goal": d["goal"] if d else None,
        "great": d["great"] if d else None,
        "reflection": {"wins": d["ref_wins"] if d else None, "lessons": d["ref_lessons"] if d else None,
                       "improve": d["ref_improve"] if d else None},
        "morning_done_at": d["morning_done_at"] if d else None,
        "targets": targets,
    }


# ---------- writes (each returns undo id; caller commits through these) ----------

def _commit(conn: sqlite3.Connection, rec: Recorder, label: str, merge: bool = False) -> int:
    undo_id = rec.save(label, merge)
    conn.commit()
    return undo_id


def set_quarter(conn: sqlite3.Connection, payload: dict[str, Any]) -> int:
    _only(payload, {"start_date", "title", "new"})
    rec = Recorder(conn)
    now = _now()
    title = _text(payload.get("title"), "title", 120) if "title" in payload else None
    quarter = current_quarter(conn)
    try:
        if quarter is None or payload.get("new") is True:
            start = _date(payload.get("start_date") or today(), "start_date")
            if quarter is not None:
                rec.row("planner_quarters", (quarter["id"],))
                conn.execute("UPDATE planner_quarters SET archived_at = ? WHERE id = ?", (now, quarter["id"]))
            cur = conn.execute(
                "INSERT INTO planner_quarters(title, start_date, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (title, start, now, now),
            )
            rec.created("planner_quarters", (int(cur.lastrowid),))
            return _commit(conn, rec, "Quarter set")
        rec.row("planner_quarters", (quarter["id"],))
        if "start_date" in payload:
            conn.execute("UPDATE planner_quarters SET start_date = ? WHERE id = ?",
                         (_date(payload["start_date"], "start_date"), quarter["id"]))
        if "title" in payload:
            conn.execute("UPDATE planner_quarters SET title = ? WHERE id = ?", (title, quarter["id"]))
        conn.execute("UPDATE planner_quarters SET updated_at = ? WHERE id = ?", (now, quarter["id"]))
        return _commit(conn, rec, "Quarter updated")
    except Exception:
        conn.rollback()
        raise


def _goal(conn: sqlite3.Connection, goal_id: int) -> sqlite3.Row:
    quarter = _require_quarter(conn)
    row = conn.execute(
        "SELECT * FROM planner_goals WHERE id = ? AND quarter_id = ? AND deleted_at IS NULL",
        (goal_id, quarter["id"]),
    ).fetchone()
    if row is None:
        raise PlannerError("goal not found")
    return row


def create_goal(conn: sqlite3.Connection, payload: dict[str, Any]) -> int:
    _only(payload, {"title", "why", "milestones", "roadmap"})
    quarter = _require_quarter(conn)
    active = conn.execute(
        "SELECT position FROM planner_goals WHERE quarter_id = ? AND deleted_at IS NULL", (quarter["id"],)
    ).fetchall()
    if len(active) >= MAX_GOALS:
        raise PlannerConflict("A quarter has at most 3 goals.")
    used = {int(r["position"]) for r in active}
    position = min(p for p in (1, 2, 3) if p not in used)
    title = _text(payload.get("title"), "title", 200, allow_empty=False)
    milestones = _milestones(payload.get("milestones", []))
    now = _now()
    rec = Recorder(conn)
    try:
        cur = conn.execute(
            "INSERT INTO planner_goals(quarter_id, position, title, why, milestones_json, roadmap, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (quarter["id"], position, title, _text(payload.get("why"), "why", MAX_LONG),
             json.dumps(milestones), _text(payload.get("roadmap"), "roadmap", MAX_LONG), now, now),
        )
        rec.created("planner_goals", (int(cur.lastrowid),))
        return _commit(conn, rec, "Goal added")
    except Exception:
        conn.rollback()
        raise


def update_goal(conn: sqlite3.Connection, goal_id: int, payload: dict[str, Any]) -> int:
    _only(payload, {"title", "why", "milestones", "roadmap", "milestone_done"})
    goal = _goal(conn, goal_id)
    rec = Recorder(conn)
    rec.row("planner_goals", (goal_id,))
    sets: dict[str, Any] = {}
    if "title" in payload:
        sets["title"] = _text(payload["title"], "title", 200, allow_empty=False)
    if "why" in payload:
        sets["why"] = _text(payload["why"], "why", MAX_LONG)
    if "roadmap" in payload:
        sets["roadmap"] = _text(payload["roadmap"], "roadmap", MAX_LONG)
    if "milestones" in payload:
        sets["milestones_json"] = json.dumps(_milestones(payload["milestones"]))
    if "milestone_done" in payload:
        spec = payload["milestone_done"]
        if not isinstance(spec, dict) or set(spec) != {"index", "done"}:
            raise PlannerError("milestone_done needs index and done")
        milestones = json.loads(sets.get("milestones_json") or goal["milestones_json"] or "[]")
        index = _int(spec["index"], "index", 0, max(len(milestones) - 1, 0))
        if not milestones:
            raise PlannerError("goal has no milestones")
        milestones[index]["done"] = _bool(spec["done"], "done")
        sets["milestones_json"] = json.dumps(milestones)
    if not sets:
        raise PlannerError("nothing to change")
    sets["updated_at"] = _now()
    try:
        conn.execute(
            "UPDATE planner_goals SET " + ", ".join(f"{k} = ?" for k in sets) + " WHERE id = ?",
            [*sets.values(), goal_id],
        )
        return _commit(conn, rec, "Goal updated")
    except Exception:
        conn.rollback()
        raise


def delete_goal(conn: sqlite3.Connection, goal_id: int) -> int:
    _goal(conn, goal_id)
    rec = Recorder(conn)
    rec.row("planner_goals", (goal_id,))
    try:
        conn.execute("UPDATE planner_goals SET deleted_at = ? WHERE id = ?", (_now(), goal_id))
        return _commit(conn, rec, "Goal removed")
    except Exception:
        conn.rollback()
        raise


def set_week(conn: sqlite3.Connection, payload: dict[str, Any]) -> int:
    _only(payload, {"week_number", "preview", "review_wins", "review_lessons", "review_improve"})
    quarter, week = _resolve_week(conn, payload)
    rec = Recorder(conn)
    try:
        row = _week_row(conn, int(quarter["id"]), week, rec)
        rec.row("planner_weeks", (int(row["id"]),))
        fields = [f for f in ("preview", "review_wins", "review_lessons", "review_improve") if f in payload]
        if not fields:
            raise PlannerError("nothing to change")
        values = [_text(payload[f], f, MAX_LONG) for f in fields]
        conn.execute(
            "UPDATE planner_weeks SET " + ", ".join(f"{f} = ?" for f in fields) + ", updated_at = ? WHERE id = ?",
            [*values, _now(), row["id"]],
        )
        label = "Weekly review saved" if any(f.startswith("review") for f in fields) else "Weekly preview saved"
        return _commit(conn, rec, label, merge=True)
    except Exception:
        conn.rollback()
        raise


def _optional_goal(conn: sqlite3.Connection, value: Any) -> int | None:
    if value is None:
        return None
    goal_id = _int(value, "goal_id", 1, 2**62)
    _goal(conn, goal_id)
    return goal_id


def _week_target(conn: sqlite3.Connection, target_id: int) -> sqlite3.Row:
    quarter = _require_quarter(conn)
    row = conn.execute(
        "SELECT wt.* FROM planner_week_targets wt JOIN planner_weeks w ON w.id = wt.week_id "
        "WHERE wt.id = ? AND wt.deleted_at IS NULL AND w.quarter_id = ?", (target_id, quarter["id"])
    ).fetchone()
    if row is None:
        raise PlannerError("weekly target not found")
    return row


def create_week_target(conn: sqlite3.Connection, payload: dict[str, Any]) -> int:
    _only(payload, {"week_number", "text", "goal_id"})
    quarter, week = _resolve_week(conn, payload)
    text = _text(payload.get("text"), "text", allow_empty=False)
    goal_id = _optional_goal(conn, payload.get("goal_id"))
    rec = Recorder(conn)
    try:
        w = _week_row(conn, int(quarter["id"]), week, rec)
        count = conn.execute(
            "SELECT COUNT(*), COALESCE(MAX(position), 0) FROM planner_week_targets "
            "WHERE week_id = ? AND deleted_at IS NULL", (w["id"],)
        ).fetchone()
        if int(count[0]) >= MAX_WEEK_TARGETS:
            raise PlannerConflict(f"A week has at most {MAX_WEEK_TARGETS} targets.")
        cur = conn.execute(
            "INSERT INTO planner_week_targets(week_id, goal_id, text, position, created_at) VALUES (?, ?, ?, ?, ?)",
            (w["id"], goal_id, text, int(count[1]) + 1, _now()),
        )
        rec.created("planner_week_targets", (int(cur.lastrowid),))
        return _commit(conn, rec, "Weekly target added")
    except Exception:
        conn.rollback()
        raise


def update_week_target(conn: sqlite3.Connection, target_id: int, payload: dict[str, Any]) -> int:
    _only(payload, {"text", "goal_id", "done", "position"})
    _week_target(conn, target_id)
    sets: dict[str, Any] = {}
    if "text" in payload:
        sets["text"] = _text(payload["text"], "text", allow_empty=False)
    if "goal_id" in payload:
        sets["goal_id"] = _optional_goal(conn, payload["goal_id"])
    if "done" in payload:
        sets["done"] = int(_bool(payload["done"], "done"))
    if "position" in payload:
        sets["position"] = _int(payload["position"], "position", 0, 999)
    if not sets:
        raise PlannerError("nothing to change")
    rec = Recorder(conn)
    rec.row("planner_week_targets", (target_id,))
    try:
        conn.execute(
            "UPDATE planner_week_targets SET " + ", ".join(f"{k} = ?" for k in sets) + " WHERE id = ?",
            [*sets.values(), target_id],
        )
        label = ("Weekly target done" if sets.get("done") else "Weekly target reopened") if "done" in sets and len(sets) == 1 else "Weekly target updated"
        return _commit(conn, rec, label)
    except Exception:
        conn.rollback()
        raise


def delete_week_target(conn: sqlite3.Connection, target_id: int) -> int:
    _week_target(conn, target_id)
    rec = Recorder(conn)
    rec.row("planner_week_targets", (target_id,))
    try:
        conn.execute("UPDATE planner_week_targets SET deleted_at = ? WHERE id = ?", (_now(), target_id))
        return _commit(conn, rec, "Weekly target removed")
    except Exception:
        conn.rollback()
        raise


def _ensure_day(conn: sqlite3.Connection, day: str, rec: Recorder) -> None:
    rec.row("planner_days", (day,))
    conn.execute(
        "INSERT OR IGNORE INTO planner_days(day, updated_at) VALUES (?, ?)", (day, _now())
    )


DAY_FIELDS = {"grateful": "grateful", "goal": "goal", "great": "great",
              "ref_wins": "ref_wins", "ref_lessons": "ref_lessons", "ref_improve": "ref_improve"}


def set_day(conn: sqlite3.Connection, payload: dict[str, Any]) -> int:
    _only(payload, {"date", *DAY_FIELDS, "morning_done"})
    day = _date(payload.get("date") or today(), "date")
    rec = Recorder(conn)
    try:
        _ensure_day(conn, day, rec)
        sets: dict[str, Any] = {}
        for key, col in DAY_FIELDS.items():
            if key in payload:
                sets[col] = _text(payload[key], key, MAX_LONG if key.startswith("ref_") else MAX_TEXT)
        if "morning_done" in payload:
            sets["morning_done_at"] = _now() if _bool(payload["morning_done"], "morning_done") else None
        if not sets:
            raise PlannerError("nothing to change")
        sets["updated_at"] = _now()
        conn.execute(
            "UPDATE planner_days SET " + ", ".join(f"{k} = ?" for k in sets) + " WHERE day = ?",
            [*sets.values(), day],
        )
        names = {"grateful": "Gratitude saved", "goal": "Today's Goal saved", "great": "Saved: what makes today great"}
        text_keys = [k for k in sets if k in names]
        if any(k.startswith("ref_") for k in sets):
            label = "Reflection saved"
        elif len(text_keys) == 1 and len(sets) == 2:
            label = names[text_keys[0]]
        elif "morning_done_at" in sets and len(sets) == 2:
            label = "Morning plan done" if sets["morning_done_at"] else "Morning plan reopened"
        else:
            label = "Day saved"
        return _commit(conn, rec, label, merge="morning_done_at" not in sets)
    except Exception:
        conn.rollback()
        raise


def _task_exists(conn: sqlite3.Connection, task_id: Any) -> int:
    tid = _int(task_id, "task_id", 1, 2**62)
    db.get_task(conn, tid)
    return tid


def set_day_target(conn: sqlite3.Connection, slot: int, payload: dict[str, Any]) -> int:
    _only(payload, {"date", "text", "task_id", "goal_id", "week_target_id", "done", "time_blocks"})
    _int(slot, "slot", 1, 3)
    day = _date(payload.get("date") or today(), "date")
    rec = Recorder(conn)
    rec.row("planner_day_targets", (day, slot))
    moved_from: int | None = None
    existing = conn.execute(
        "SELECT * FROM planner_day_targets WHERE day = ? AND slot = ?", (day, slot)
    ).fetchone()
    row = dict(existing) if existing else {"text": None, "task_id": None, "goal_id": None,
                                            "week_target_id": None, "done": 0, "blocks_json": "[]"}
    if "task_id" in payload:
        if payload["task_id"] is None:
            row["task_id"] = None
        else:
            tid = _task_exists(conn, payload["task_id"])
            dup = conn.execute(
                "SELECT slot FROM planner_day_targets WHERE day = ? AND task_id = ? AND slot != ?",
                (day, tid, slot),
            ).fetchone()
            if dup is not None:
                moved_from = int(dup["slot"])
            changed_source = row["task_id"] != tid
            row["task_id"] = tid
            row["text"] = None
            if changed_source:
                link = conn.execute(
                    "SELECT goal_id, week_target_id FROM planner_links WHERE task_id = ?", (tid,)
                ).fetchone()
                if "goal_id" not in payload:
                    row["goal_id"] = link["goal_id"] if link is not None else None
                if "week_target_id" not in payload:
                    row["week_target_id"] = link["week_target_id"] if link is not None else None
    if "text" in payload:
        row["text"] = _text(payload["text"], "text")
        if row["text"] is not None and "task_id" not in payload:
            row["task_id"] = None
            if "week_target_id" not in payload:
                row["week_target_id"] = None
    if "goal_id" in payload:
        row["goal_id"] = _optional_goal(conn, payload["goal_id"])
    if "week_target_id" in payload:
        if payload["week_target_id"] is None:
            row["week_target_id"] = None
        else:
            wt = _week_target(conn, _int(payload["week_target_id"], "week_target_id", 1, 2**62))
            changed_wt = row["week_target_id"] != int(wt["id"])
            row["week_target_id"] = int(wt["id"])
            if "goal_id" not in payload and (changed_wt or row["goal_id"] is None):
                row["goal_id"] = wt["goal_id"]
    if "time_blocks" in payload:
        row["blocks_json"] = json.dumps(_blocks(payload["time_blocks"]))
    if existing is not None and "done" not in payload and (
        row["task_id"] != existing["task_id"] or row["text"] != existing["text"]
    ):
        row["done"] = 0
    task_change: str | None = None
    if "done" in payload:
        want = _bool(payload["done"], "done")
        if row["task_id"] is not None:
            task = db.get_task(conn, int(row["task_id"]))
            if want and task["status"] == "open":
                task_change = "complete"
            elif not want and task["status"] == "done":
                task_change = "reopen"
            elif want and task["status"] not in ("open", "done"):
                raise PlannerConflict("That item is no longer on your list.")
            rec.task(int(task["id"]), task["status"])
        row["done"] = int(want)
    if row["task_id"] is None and not row["text"]:
        raise PlannerError("Type a Target or pick one from your list.")
    try:
        if moved_from is not None:
            rec.row("planner_day_targets", (day, moved_from))
            conn.execute("DELETE FROM planner_day_targets WHERE day = ? AND slot = ?", (day, moved_from))
        conn.execute(
            "INSERT INTO planner_day_targets(day, slot, text, task_id, goal_id, week_target_id, done, blocks_json, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(day, slot) DO UPDATE SET text = excluded.text, "
            "task_id = excluded.task_id, goal_id = excluded.goal_id, week_target_id = excluded.week_target_id, "
            "done = excluded.done, blocks_json = excluded.blocks_json, updated_at = excluded.updated_at",
            (day, slot, row["text"], row["task_id"], row["goal_id"], row["week_target_id"], row["done"],
             row["blocks_json"], _now()),
        )
        _ensure_day(conn, day, rec)
        if "done" in payload and set(payload) <= {"done", "date"}:
            label = f"Target {slot} done" if row["done"] else f"Target {slot} reopened"
        elif moved_from is not None:
            label = f"Moved to Target {slot}"
        else:
            label = f"Target {slot} set"
        undo_id = _commit(conn, rec, label)
    except Exception:
        conn.rollback()
        raise
    if task_change == "complete":
        db.complete_task(conn, int(row["task_id"]))
    elif task_change == "reopen":
        db.reopen_task(conn, int(row["task_id"]))
    return undo_id


def clear_day_target(conn: sqlite3.Connection, slot: int, payload: dict[str, Any]) -> int:
    _only(payload, {"date"})
    _int(slot, "slot", 1, 3)
    day = _date(payload.get("date") or today(), "date")
    rec = Recorder(conn)
    rec.row("planner_day_targets", (day, slot))
    try:
        conn.execute("DELETE FROM planner_day_targets WHERE day = ? AND slot = ?", (day, slot))
        return _commit(conn, rec, f"Target {slot} cleared")
    except Exception:
        conn.rollback()
        raise


def set_link(conn: sqlite3.Connection, payload: dict[str, Any]) -> int:
    _only(payload, {"task_id", "goal_id", "week_target_id"})
    tid = _task_exists(conn, payload.get("task_id"))
    goal_id = _optional_goal(conn, payload.get("goal_id"))
    wt_id = None
    if payload.get("week_target_id") is not None:
        wt = _week_target(conn, _int(payload["week_target_id"], "week_target_id", 1, 2**62))
        wt_id = int(wt["id"])
        if goal_id is None:
            goal_id = wt["goal_id"]
    if goal_id is None and wt_id is None:
        raise PlannerError("link needs goal_id or week_target_id")
    if "week_target_id" not in payload:
        old = conn.execute("SELECT week_target_id FROM planner_links WHERE task_id = ?", (tid,)).fetchone()
        if old is not None and old["week_target_id"] is not None:
            owner = conn.execute(
                "SELECT goal_id FROM planner_week_targets WHERE id = ? AND deleted_at IS NULL",
                (old["week_target_id"],),
            ).fetchone()
            if owner is not None and owner["goal_id"] == goal_id:
                wt_id = int(old["week_target_id"])
    rec = Recorder(conn)
    rec.row("planner_links", (tid,))
    try:
        conn.execute(
            "INSERT INTO planner_links(task_id, goal_id, week_target_id, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(task_id) DO UPDATE SET goal_id = excluded.goal_id, week_target_id = excluded.week_target_id",
            (tid, goal_id, wt_id, _now()),
        )
        return _commit(conn, rec, "Item linked")
    except Exception:
        conn.rollback()
        raise


def delete_link(conn: sqlite3.Connection, task_id: int) -> int:
    row = conn.execute("SELECT task_id FROM planner_links WHERE task_id = ?", (task_id,)).fetchone()
    if row is None:
        raise PlannerError("link not found")
    rec = Recorder(conn)
    rec.row("planner_links", (task_id,))
    try:
        conn.execute("DELETE FROM planner_links WHERE task_id = ?", (task_id,))
        return _commit(conn, rec, "Item unlinked")
    except Exception:
        conn.rollback()
        raise


def list_marks(conn: sqlite3.Connection, day: str) -> dict[str, Any]:
    """Small read for the list page: which open items are today's Targets."""
    rows = conn.execute(
        "SELECT slot, task_id FROM planner_day_targets WHERE day = ? AND task_id IS NOT NULL", (day,)
    ).fetchall()
    d = conn.execute("SELECT morning_done_at FROM planner_days WHERE day = ?", (day,)).fetchone()
    return {"enabled": True, "targets": {str(r["task_id"]): int(r["slot"]) for r in rows},
            "morning_done": bool(d and d["morning_done_at"]),
            "has_quarter": current_quarter(conn) is not None,
            "today": day, "hour": db.eastern_now(db.utc_now()).hour}
