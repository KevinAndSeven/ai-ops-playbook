"""SQLite storage and shared time rules for The Get After It List."""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from rollover import apply_rollover


APP_ROOT = Path(__file__).resolve().parent
EASTERN = ZoneInfo("America/New_York")
RUNTIME_DIRS = (
    "data",
    "inbox",
    "inbox/processed",
    "inbox/failed",
    "exports",
    "exports/history",
    "backups",
    "logs",
)


class TaskNotFoundError(LookupError):
    pass


class ValidationError(ValueError):
    pass


def runtime_home(home: str | os.PathLike[str] | None = None) -> Path:
    if home is not None:
        return Path(home).expanduser().resolve()
    configured = os.environ.get("GAIL_HOME")
    if configured:
        return Path(configured).expanduser().resolve()
    return APP_ROOT


def ensure_runtime(home: str | os.PathLike[str] | None = None) -> Path:
    root = runtime_home(home)
    root.mkdir(parents=True, exist_ok=True)
    for relative in RUNTIME_DIRS:
        path = root / relative
        path.mkdir(parents=True, exist_ok=True)
        os.chmod(path, 0o700)
    config_path = root / "config.json"
    if not config_path.exists():
        settings = json.loads((APP_ROOT / "config.example.json").read_text(encoding="utf-8"))
        settings["local_token"] = secrets.token_urlsafe(32)
        with os.fdopen(os.open(config_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
            json.dump(settings, out, indent=2)
        os.chmod(config_path, 0o600)
    return root


def database_path(home: str | os.PathLike[str] | None = None) -> Path:
    return runtime_home(home) / "data" / "tasks.db"


def connect(path: str | os.PathLike[str]) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _migrate_before_schema(conn: sqlite3.Connection) -> None:
    """Add sort_order to an existing tasks table, keeping every row."""
    columns = _table_columns(conn, "tasks")
    if columns and "sort_order" not in columns:
        conn.execute("ALTER TABLE tasks ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0")
        rows = conn.execute("SELECT id FROM tasks ORDER BY plan_date, position, id").fetchall()
        for rank, row in enumerate(rows, start=1):
            conn.execute("UPDATE tasks SET sort_order = ? WHERE id = ?", (rank, row[0]))
        conn.commit()
        columns = _table_columns(conn, "tasks")
    if columns and "list_group" not in columns:
        conn.execute("ALTER TABLE tasks ADD COLUMN list_group TEXT")
        conn.commit()


def _migrate_after_schema(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_sort ON tasks(sort_order, id)")


def next_sort_order(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 AS next FROM tasks").fetchone()
    return int(row["next"] if hasattr(row, "keys") else row[0])


def top_sort_order(conn: sqlite3.Connection) -> int:
    """A sort_order below every existing task, so a new row lands at index 0."""
    row = conn.execute("SELECT COALESCE(MIN(sort_order), 1) - 1 AS top FROM tasks").fetchone()
    return int(row["top"] if hasattr(row, "keys") else row[0])


def place_open_tasks_after(conn: sqlite3.Connection, after_id: int, task_ids: list[int]) -> None:
    """Place task_ids immediately after after_id, keeping everyone else's relative order."""
    if not task_ids:
        return
    rows = conn.execute("SELECT id FROM tasks ORDER BY sort_order, position, id").fetchall()
    ids = [int(row["id"]) for row in rows]
    if after_id not in ids:
        raise TaskNotFoundError("task not found")
    moving: list[int] = []
    for task_id in task_ids:
        if task_id == after_id:
            continue
        if task_id not in ids:
            raise TaskNotFoundError("task not found")
        if task_id not in moving:
            moving.append(task_id)
    for task_id in moving:
        ids.remove(task_id)
    index = ids.index(after_id)
    for offset, task_id in enumerate(moving, start=1):
        ids.insert(index + offset, task_id)
    for rank, task_id in enumerate(ids, start=1):
        conn.execute("UPDATE tasks SET sort_order = ? WHERE id = ?", (rank, task_id))



def initialize(
    home: str | os.PathLike[str] | None = None,
    must_do_cap: int | None = None,
) -> Path:
    root = ensure_runtime(home)
    path = root / "data" / "tasks.db"
    conn = connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        _migrate_before_schema(conn)
        conn.executescript((APP_ROOT / "schema.sql").read_text(encoding="utf-8"))
        _migrate_after_schema(conn)
        if must_do_cap is not None:
            if isinstance(must_do_cap, bool) or not isinstance(must_do_cap, int) or not 1 <= must_do_cap <= 99:
                raise ValidationError("must_do_cap must be an integer from 1 to 99")
            conn.execute(
                "INSERT INTO meta(key, value) VALUES ('must_do_cap', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(must_do_cap),),
            )
        conn.commit()
    finally:
        conn.close()
    os.chmod(path, 0o600)
    return path


def parse_now(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=EASTERN)
    return parsed.astimezone(timezone.utc)


def utc_now() -> datetime:
    return parse_now(os.environ.get("GAIL_NOW"))


def utc_timestamp(now: datetime | None = None) -> str:
    value = (now or utc_now()).astimezone(timezone.utc)
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def eastern_now(now: datetime | None = None) -> datetime:
    return (now or utc_now()).astimezone(EASTERN)


def today_string(now: datetime | None = None) -> str:
    return eastern_now(now).date().isoformat()


def day_bounds_utc(day: str | date) -> tuple[str, str]:
    value = date.fromisoformat(day) if isinstance(day, str) else day
    start = datetime.combine(value, time.min, EASTERN).astimezone(timezone.utc)
    end = datetime.combine(value + timedelta(days=1), time.min, EASTERN).astimezone(timezone.utc)
    return utc_timestamp(start), utc_timestamp(end)


def _json_detail(value: dict[str, Any]) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def _validate_date(value: Any, field: str, allow_none: bool = False) -> str | None:
    if value is None and allow_none:
        return None
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(f"{field} must use YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise ValidationError(f"{field} must use YYYY-MM-DD")
    return value


def _validate_title(title: Any) -> str:
    if not isinstance(title, str):
        raise ValidationError("title must be text")
    cleaned = " ".join(title.split())
    if not cleaned:
        raise ValidationError("title is required")
    if len(cleaned) > 200:
        raise ValidationError("title must be 200 characters or fewer")
    return cleaned


def _validate_list_group(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError("list_group must be text")
    clean = value.strip()
    if not clean:
        return None
    if len(clean) > 80:
        raise ValidationError("list_group must be 80 characters or fewer")
    return clean


def _validate_notes(notes: Any) -> str | None:
    if notes is None:
        return None
    if not isinstance(notes, str):
        raise ValidationError("notes must be text")
    if len(notes) > 10000:
        raise ValidationError("notes must be 10000 characters or fewer")
    return notes


def meta_value(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row else default


def must_do_cap(conn: sqlite3.Connection) -> int:
    value = meta_value(conn, "must_do_cap", "3")
    try:
        cap = int(value or "3")
    except ValueError:
        cap = 3
    return max(1, cap)


def next_position(conn: sqlite3.Connection, plan_date: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(position), 0) + 1 AS next FROM tasks WHERE plan_date = ?",
        (plan_date,),
    ).fetchone()
    return int(row["next"])


def open_must_count(conn: sqlite3.Connection, plan_date: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS count FROM tasks "
        "WHERE status = 'open' AND plan_date = ? AND must_do = 1",
        (plan_date,),
    ).fetchone()
    return int(row["count"])


def row_to_task(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["must_do"] = bool(item["must_do"])
    item["wanted_must_do"] = bool(item["wanted_must_do"])
    return item


def attach_subtask_counts(conn: sqlite3.Connection, tasks: list[dict[str, Any]]) -> None:
    """Set subtask_total/subtask_done on each task dict, in one batch query."""
    ids = sorted({int(task["id"]) for task in tasks})
    counts: dict[int, tuple[int, int]] = {}
    if ids:
        placeholders = ",".join("?" * len(ids))
        rows = conn.execute(
            f"SELECT task_id, COUNT(*) AS total, COALESCE(SUM(done), 0) AS done "
            f"FROM subtasks WHERE task_id IN ({placeholders}) AND deleted_at IS NULL "
            f"GROUP BY task_id",
            ids,
        ).fetchall()
        counts = {int(row["task_id"]): (int(row["total"]), int(row["done"])) for row in rows}
    for task in tasks:
        total, done = counts.get(int(task["id"]), (0, 0))
        task["subtask_total"] = total
        task["subtask_done"] = done


def get_task(conn: sqlite3.Connection, task_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise TaskNotFoundError("task not found")
    task = row_to_task(row)
    attach_subtask_counts(conn, [task])
    return task


def create_task(
    conn: sqlite3.Connection,
    title: Any,
    *,
    notes: Any = None,
    plan_date: str | None = None,
    due_date: Any = None,
    must_do: bool = False,
    later: bool = False,
    source: str = "manual",
    intake_id: int | None = None,
    list_group: Any = None,
    now: datetime | None = None,
    commit: bool = True,
) -> tuple[dict[str, Any], bool]:
    clean_title = _validate_title(title)
    clean_notes = _validate_notes(notes)
    clean_group = _validate_list_group(list_group)
    if type(must_do) is not bool or type(later) is not bool:
        raise ValidationError("must_do and later must be true or false")
    if not isinstance(source, str) or not source or len(source) > 80:
        raise ValidationError("source is invalid")
    current = now or utc_now()
    target_date = _validate_date(plan_date or today_string(current), "plan_date")
    clean_due = _validate_date(due_date, "due_date", allow_none=True)
    status = "later" if later else "open"
    effective_must = must_do
    wanted = False
    conflict = False
    if status == "open" and target_date == today_string(current) and must_do:
        if open_must_count(conn, target_date) >= must_do_cap(conn):
            effective_must = False
            wanted = True
            conflict = True
    position = next_position(conn, target_date)
    # Must-do and Later keep the old append-at-the-bottom order. A new item in Up next
    # (including one bumped out of Daily focus by the cap) goes to the very top instead.
    sort_order = top_sort_order(conn) if status == "open" and not effective_must else next_sort_order(conn)
    timestamp = utc_timestamp(current)
    try:
        cursor = conn.execute(
            "INSERT INTO tasks(title, notes, plan_date, due_date, must_do, wanted_must_do, "
            "position, status, created_at, source, intake_id, sort_order, list_group) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_title,
                clean_notes,
                target_date,
                clean_due,
                int(effective_must),
                int(wanted),
                position,
                status,
                timestamp,
                source,
                intake_id,
                sort_order,
                clean_group,
            ),
        )
        task_id = int(cursor.lastrowid)
        conn.execute(
            "INSERT INTO events(task_id, ts, kind, detail) VALUES (?, ?, 'created', ?)",
            (
                task_id,
                timestamp,
                _json_detail(
                    {
                        "plan_date": target_date,
                        "must_do": effective_must,
                        "wanted_must_do": wanted,
                    }
                ),
            ),
        )
        if commit:
            conn.commit()
    except Exception:
        if commit:
            conn.rollback()
        raise
    return get_task(conn, task_id), conflict


def complete_task(conn: sqlite3.Connection, task_id: int, now: datetime | None = None) -> dict[str, Any]:
    task = get_task(conn, task_id)
    if task["status"] == "done":
        return task
    current = now or utc_now()
    timestamp = utc_timestamp(current)
    with conn:
        conn.execute(
            "UPDATE tasks SET status = 'done', closed_at = ?, wanted_must_do = 0 WHERE id = ?",
            (timestamp, task_id),
        )
        conn.execute(
            "INSERT INTO events(task_id, ts, kind, detail) VALUES (?, ?, 'completed', ?)",
            (
                task_id,
                timestamp,
                _json_detail(
                    {"plan_date": task["plan_date"], "must_do": bool(task["must_do"])}
                ),
            ),
        )
    return get_task(conn, task_id)


def reopen_task(conn: sqlite3.Connection, task_id: int, now: datetime | None = None) -> tuple[dict[str, Any], bool]:
    task = get_task(conn, task_id)
    if task["status"] == "open":
        return task, False
    current = now or utc_now()
    target = today_string(current)
    conflict = False
    must_value = bool(task["must_do"])
    wanted = bool(task["wanted_must_do"])
    if must_value and open_must_count(conn, target) >= must_do_cap(conn):
        must_value = False
        wanted = True
        conflict = True
    position = task["position"] if task["plan_date"] == target else next_position(conn, target)
    timestamp = utc_timestamp(current)
    with conn:
        conn.execute(
            "UPDATE tasks SET status = 'open', plan_date = ?, position = ?, closed_at = NULL, "
            "must_do = ?, wanted_must_do = ? WHERE id = ?",
            (target, position, int(must_value), int(wanted), task_id),
        )
        conn.execute(
            "INSERT INTO events(task_id, ts, kind, detail) VALUES (?, ?, 'reopened', NULL)",
            (task_id, timestamp),
        )
    return get_task(conn, task_id), conflict


def drop_task(conn: sqlite3.Connection, task_id: int, now: datetime | None = None) -> dict[str, Any]:
    task = get_task(conn, task_id)
    if task["status"] == "dropped":
        return task
    timestamp = utc_timestamp(now or utc_now())
    with conn:
        conn.execute(
            "UPDATE tasks SET status = 'dropped', closed_at = ?, wanted_must_do = 0 WHERE id = ?",
            (timestamp, task_id),
        )
        conn.execute(
            "INSERT INTO events(task_id, ts, kind, detail) VALUES (?, ?, 'dropped', NULL)",
            (task_id, timestamp),
        )
    return get_task(conn, task_id)


def move_later(conn: sqlite3.Connection, task_id: int, now: datetime | None = None) -> dict[str, Any]:
    task = get_task(conn, task_id)
    if task["status"] == "later":
        return task
    timestamp = utc_timestamp(now or utc_now())
    with conn:
        conn.execute(
            "UPDATE tasks SET status = 'later', closed_at = NULL WHERE id = ?",
            (task_id,),
        )
        conn.execute(
            "INSERT INTO events(task_id, ts, kind, detail) VALUES (?, ?, 'moved_later', NULL)",
            (task_id, timestamp),
        )
    return get_task(conn, task_id)


def move_today(conn: sqlite3.Connection, task_id: int, now: datetime | None = None) -> tuple[dict[str, Any], bool]:
    task = get_task(conn, task_id)
    current = now or utc_now()
    target = today_string(current)
    conflict = False
    must_value = bool(task["must_do"])
    wanted = bool(task["wanted_must_do"])
    already_counted = task["status"] == "open" and task["plan_date"] == target and must_value
    if must_value and not already_counted and open_must_count(conn, target) >= must_do_cap(conn):
        must_value = False
        wanted = True
        conflict = True
    position = task["position"] if task["plan_date"] == target else next_position(conn, target)
    with conn:
        conn.execute(
            "UPDATE tasks SET status = 'open', plan_date = ?, position = ?, closed_at = NULL, "
            "rollover_count = 0, must_do = ?, wanted_must_do = ? WHERE id = ?",
            (target, position, int(must_value), int(wanted), task_id),
        )
    return get_task(conn, task_id), conflict


def set_task_must_do(
    conn: sqlite3.Connection,
    task_id: int,
    value: bool,
    now: datetime | None = None,
) -> tuple[dict[str, Any], bool]:
    if type(value) is not bool:
        raise ValidationError("value must be true or false")
    task = get_task(conn, task_id)
    current = now or utc_now()
    target = today_string(current)
    timestamp = utc_timestamp(current)
    if value and task["must_do"]:
        return task, False
    if not value and not task["must_do"] and not task["wanted_must_do"]:
        return task, False
    if value and task["status"] == "open" and task["plan_date"] == target:
        if open_must_count(conn, target) >= must_do_cap(conn):
            with conn:
                conn.execute(
                    "UPDATE tasks SET must_do = 0, wanted_must_do = 1 WHERE id = ?",
                    (task_id,),
                )
            return get_task(conn, task_id), True
    kind = "must_do_set" if value else "must_do_unset"
    with conn:
        conn.execute(
            "UPDATE tasks SET must_do = ?, wanted_must_do = 0 WHERE id = ?",
            (int(value), task_id),
        )
        conn.execute(
            "INSERT INTO events(task_id, ts, kind, detail) VALUES (?, ?, ?, ?)",
            (task_id, timestamp, kind, _json_detail({"plan_date": task["plan_date"]})),
        )
    return get_task(conn, task_id), False


def run_rollover(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    current = now or utc_now()
    return apply_rollover(conn, today_string(current), utc_timestamp(current))


def _parse_timestamp(value: str) -> datetime:
    return parse_now(value)


def _completed_task_days(conn: sqlite3.Connection) -> dict[str, set[int]]:
    """Days on which tasks were completed. A later 'reopened' event cancels the latest completion."""
    pending: dict[int, list[str]] = {}
    rows = conn.execute(
        "SELECT task_id, ts, kind FROM events WHERE kind IN ('completed', 'reopened') ORDER BY id"
    ).fetchall()
    for row in rows:
        task_id = int(row["task_id"])
        if row["kind"] == "completed":
            day = _parse_timestamp(row["ts"]).astimezone(EASTERN).date().isoformat()
            pending.setdefault(task_id, []).append(day)
        elif pending.get(task_id):
            pending[task_id].pop()
    result: dict[str, set[int]] = {}
    for task_id, days in pending.items():
        for day in days:
            result.setdefault(day, set()).add(task_id)
    return result


def _must_plan_days(conn: sqlite3.Connection) -> dict[str, set[int]]:
    result: dict[str, set[int]] = {}
    rows = conn.execute("SELECT id, plan_date FROM tasks WHERE must_do = 1").fetchall()
    for row in rows:
        result.setdefault(str(row["plan_date"]), set()).add(int(row["id"]))
    history = conn.execute(
        "SELECT task_id, kind, detail FROM events "
        "WHERE kind IN ('created', 'completed', 'must_do_set', 'must_do_unset')"
    ).fetchall()
    for row in history:
        try:
            detail = json.loads(row["detail"] or "{}")
            if row["kind"] not in {"must_do_set", "must_do_unset"} and detail.get("must_do") is not True:
                continue
            plan_date = date.fromisoformat(detail["plan_date"]).isoformat()
        except (TypeError, ValueError, KeyError, json.JSONDecodeError):
            continue
        result.setdefault(plan_date, set()).add(int(row["task_id"]))
    rolled = conn.execute("SELECT task_id, detail FROM events WHERE kind = 'rolled'").fetchall()
    for row in rolled:
        try:
            detail = json.loads(row["detail"] or "{}")
            if detail.get("must_do") is not True:
                continue
            start = date.fromisoformat(detail["from"])
            end = date.fromisoformat(detail["to"])
        except (TypeError, ValueError, KeyError, json.JSONDecodeError):
            continue
        cursor = start
        while cursor < end:
            result.setdefault(cursor.isoformat(), set()).add(int(row["task_id"]))
            cursor += timedelta(days=1)
    return result


def daily_must_stats(conn: sqlite3.Connection, day: str) -> tuple[int, int]:
    planned = _must_plan_days(conn).get(day, set())
    completed = _completed_task_days(conn).get(day, set())
    return len(planned & completed), len(planned)


def streak_count(conn: sqlite3.Connection, before_day: str) -> int:
    planned = _must_plan_days(conn)
    completed = _completed_task_days(conn)
    cutoff = date.fromisoformat(before_day)
    active_days = sorted(
        (date.fromisoformat(day) for day, ids in planned.items() if ids and date.fromisoformat(day) < cutoff),
        reverse=True,
    )
    streak = 0
    for day in active_days:
        key = day.isoformat()
        if planned[key].issubset(completed.get(key, set())):
            streak += 1
        else:
            break
    return streak


def _format_close_time(timestamp: str) -> str:
    local = _parse_timestamp(timestamp).astimezone(EASTERN)
    return local.strftime("%I:%M %p").lstrip("0")


def _closed_on_day(conn: sqlite3.Connection, day: str) -> list[dict[str, Any]]:
    start, end = day_bounds_utc(day)
    rows = conn.execute(
        "SELECT * FROM tasks WHERE status = 'done' AND closed_at >= ? AND closed_at < ? "
        "ORDER BY closed_at DESC, id DESC",
        (start, end),
    ).fetchall()
    items = [row_to_task(row) for row in rows]
    for item in items:
        item["close_time"] = _format_close_time(item["closed_at"])
    return items


def today_snapshot(conn: sqlite3.Connection, now: datetime | None = None) -> dict[str, Any]:
    current = now or utc_now()
    today = today_string(current)
    yesterday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    cap = must_do_cap(conn)
    must_rows = conn.execute(
        "SELECT * FROM tasks WHERE status = 'open' AND plan_date = ? AND must_do = 1 "
        "ORDER BY sort_order, position, id",
        (today,),
    ).fetchall()
    must_items = [row_to_task(row) for row in must_rows]
    visible_must = must_items[:cap]
    overflow = must_items[cap:]
    other_rows = conn.execute(
        "SELECT * FROM tasks WHERE status = 'open' AND plan_date = ? AND must_do = 0 "
        "ORDER BY sort_order, position, id",
        (today,),
    ).fetchall()
    other = [row_to_task(row) for row in other_rows]
    current_must_rows = conn.execute(
        "SELECT status FROM tasks WHERE plan_date = ? AND must_do = 1 "
        "AND status IN ('open', 'done')",
        (today,),
    ).fetchall()
    must_total = len(current_must_rows)
    must_done = sum(1 for row in current_must_rows if row["status"] == "done")
    closed_today = _closed_on_day(conn, today)
    must_closed_today = sum(1 for item in closed_today if item["must_do"])
    yesterday_done, yesterday_total = daily_must_stats(conn, yesterday)
    later_count = int(
        conn.execute("SELECT COUNT(*) AS count FROM tasks WHERE status = 'later'").fetchone()["count"]
    )
    unparsed_count = int(
        conn.execute("SELECT COUNT(*) AS count FROM intake WHERE status = 'unparsed'").fetchone()["count"]
    )
    stale_rows = conn.execute(
        "SELECT * FROM tasks WHERE status = 'open' AND plan_date = ? AND rollover_count >= 3 "
        "ORDER BY sort_order, position, id",
        (today,),
    ).fetchall()
    stale_items = [row_to_task(row) for row in stale_rows]
    attach_subtask_counts(conn, must_items + other + closed_today + stale_items)
    return {
        "date": today,
        "header": {
            "must_done": must_done,
            "must_total": must_total,
            "must_open": min(len(must_items), cap),
            "must_closed_today": must_closed_today,
            "yesterday_done": yesterday_done,
            "yesterday_total": yesterday_total,
            "streak": streak_count(conn, today),
        },
        "must_dos": visible_must,
        "closed_today": closed_today,
        "other_today": other,
        "later_count": later_count,
        "unparsed_count": unparsed_count,
        "stale": stale_items,
        "over_cap": len(must_items) if len(must_items) > cap else 0,
        "overflow_must_dos": overflow,
        "must_open_count": len(must_items),
        "must_do_cap": cap,
        "now_hour": eastern_now(current).hour,
    }


def later_tasks(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM tasks WHERE status = 'later' ORDER BY sort_order, position, id"
    ).fetchall()
    items = [row_to_task(row) for row in rows]
    attach_subtask_counts(conn, items)
    return items


def unparsed_items(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, received_at, filename, raw_text, error FROM intake "
        "WHERE status = 'unparsed' ORDER BY received_at, id"
    ).fetchall()
    return [dict(row) for row in rows]


def closed_titles(conn: sqlite3.Connection, day: str) -> list[str]:
    start, end = day_bounds_utc(day)
    rows = conn.execute(
        "SELECT tasks.title, events.task_id, MAX(events.ts) AS completed_at "
        "FROM events JOIN tasks ON tasks.id = events.task_id "
        "WHERE events.kind = 'completed' AND tasks.status = 'done' AND events.ts >= ? AND events.ts < ? "
        "GROUP BY events.task_id, tasks.title ORDER BY completed_at DESC, events.task_id DESC",
        (start, end),
    ).fetchall()
    return [str(row["title"]) for row in rows]


UNDO_FIELDS = (
    "status",
    "plan_date",
    "position",
    "closed_at",
    "must_do",
    "wanted_must_do",
    "rollover_count",
    "due_date",
    "sort_order",
)
UNDO_LABELS = {
    "complete": "Done",
    "reopen": "Reopened",
    "drop": "Dropped",
    "later": "Moved to Later",
    "today": "Rolled to today",
    "must_do": "Must-do changed",
}


class UndoError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _undo_state(task: dict[str, Any]) -> dict[str, Any]:
    return {field: task[field] for field in UNDO_FIELDS}


def record_undo(
    conn: sqlite3.Connection,
    action: str,
    before: dict[str, Any],
    after: dict[str, Any],
    now: datetime | None = None,
) -> int | None:
    """Store a snapshot pair so the action can be undone. Returns None for a no-op."""
    prior = _undo_state(before)
    later_state = _undo_state(after)
    if prior == later_state:
        return None
    with conn:
        cursor = conn.execute(
            "INSERT INTO undo_log(task_id, action, before_json, after_json, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                before["id"],
                action,
                json.dumps(prior, sort_keys=True),
                json.dumps(later_state, sort_keys=True),
                utc_timestamp(now or utc_now()),
            ),
        )
    return int(cursor.lastrowid)


def undo_action(
    conn: sqlite3.Connection,
    task_id: int,
    undo_id: Any,
    now: datetime | None = None,
) -> dict[str, Any]:
    if isinstance(undo_id, bool) or not isinstance(undo_id, int):
        raise UndoError(400, "undo_id is required.")
    row = conn.execute("SELECT * FROM undo_log WHERE id = ?", (undo_id,)).fetchone()
    if row is None or int(row["task_id"]) != task_id:
        raise UndoError(404, "Nothing to undo.")
    if row["used_at"] is not None:
        raise UndoError(409, "Already undone.")
    task = get_task(conn, task_id)
    expected = json.loads(row["after_json"])
    current_state = _undo_state(task)
    if any(current_state[field] != expected[field] for field in UNDO_FIELDS):
        raise UndoError(409, "Task changed since that action. Undo is no longer safe.")
    before = json.loads(row["before_json"])
    timestamp = utc_timestamp(now or utc_now())
    with conn:
        conn.execute(
            "UPDATE tasks SET status = ?, plan_date = ?, position = ?, closed_at = ?, must_do = ?, "
            "wanted_must_do = ?, rollover_count = ?, due_date = ?, sort_order = ? WHERE id = ?",
            (
                before["status"],
                before["plan_date"],
                before["position"],
                before["closed_at"],
                before["must_do"],
                before["wanted_must_do"],
                before["rollover_count"],
                before["due_date"],
                before["sort_order"],
                task_id,
            ),
        )
        if before["status"] == "done":
            conn.execute(
                "INSERT INTO events(task_id, ts, kind, detail) VALUES (?, ?, 'completed', ?)",
                (
                    task_id,
                    before["closed_at"] or timestamp,
                    _json_detail(
                        {"plan_date": before["plan_date"], "must_do": bool(before["must_do"]), "undo": row["action"]}
                    ),
                ),
            )
        elif before["status"] != expected["status"]:
            conn.execute(
                "INSERT INTO events(task_id, ts, kind, detail) VALUES (?, ?, 'reopened', ?)",
                (task_id, timestamp, _json_detail({"undo": row["action"]})),
            )
        conn.execute("UPDATE undo_log SET used_at = ? WHERE id = ?", (timestamp, undo_id))
    return get_task(conn, task_id)


def set_notes(conn: sqlite3.Connection, task_id: int, notes: Any) -> dict[str, Any]:
    if notes is not None and not isinstance(notes, str):
        raise ValidationError("notes must be text")
    clean = None if notes is None or not notes.strip() else _validate_notes(notes.strip())
    get_task(conn, task_id)
    with conn:
        conn.execute("UPDATE tasks SET notes = ? WHERE id = ?", (clean, task_id))
    return get_task(conn, task_id)


def reorder_tasks(conn: sqlite3.Connection, ids: Any) -> list[int]:
    """Reorder a visible list. The listed tasks swap among their own sort_order slots."""
    if not isinstance(ids, list) or not 1 <= len(ids) <= 1000:
        raise ValidationError("ids must be a list of 1 to 1000 task ids")
    if any(isinstance(item, bool) or not isinstance(item, int) for item in ids):
        raise ValidationError("ids must be whole numbers")
    if len(set(ids)) != len(ids):
        raise ValidationError("ids must not repeat")
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT id, sort_order FROM tasks WHERE id IN ({placeholders})", ids
    ).fetchall()
    if len(rows) != len(ids):
        raise TaskNotFoundError("unknown task id")
    slots = sorted(int(row["sort_order"]) for row in rows)
    if len(set(slots)) != len(slots):
        # Repair duplicate slots by moving to fresh bottom slots, keeping the requested order.
        start = next_sort_order(conn)
        slots = list(range(start, start + len(ids)))
    with conn:
        for task_id, slot in zip(ids, slots):
            conn.execute("UPDATE tasks SET sort_order = ? WHERE id = ?", (slot, task_id))
    return list(ids)


TITLE_PREFIX = re.compile(r"^\[[^\]]+\]\s*")


def rename_task(conn: sqlite3.Connection, task_id: int, text: Any) -> dict[str, Any]:
    """Change the visible name. A stored owner prefix such as "[Home] " is kept as it is."""
    task = get_task(conn, task_id)
    if not isinstance(text, str):
        raise ValidationError("title must be text")
    clean = " ".join(text.split())
    if not clean:
        raise ValidationError("title is required")
    match = TITLE_PREFIX.match(task["title"])
    title = (match.group(0) if match else "") + clean
    if len(title) > 200:
        raise ValidationError("title must be 200 characters or fewer")
    with conn:
        conn.execute("UPDATE tasks SET title = ? WHERE id = ?", (title, task_id))
    return get_task(conn, task_id)


def set_list_group(conn: sqlite3.Connection, task_id: int, value: Any) -> dict[str, Any]:
    """Set or clear a task's category. None (or blank) clears it."""
    clean = _validate_list_group(value)
    get_task(conn, task_id)
    with conn:
        conn.execute("UPDATE tasks SET list_group = ? WHERE id = ?", (clean, task_id))
    return get_task(conn, task_id)


def list_categories(conn: sqlite3.Connection) -> list[str]:
    """Every distinct category in use, A to Z (case-insensitive)."""
    rows = conn.execute(
        "SELECT DISTINCT list_group FROM tasks WHERE list_group IS NOT NULL AND list_group != ''"
    ).fetchall()
    names = [str(row["list_group"]) for row in rows]
    names.sort(key=lambda name: name.lower())
    return names


def rename_category(conn: sqlite3.Connection, from_name: Any, to_name: Any) -> int:
    """Rename a category across every task that has it. Returns how many tasks changed."""
    clean_from = _validate_list_group(from_name)
    clean_to = _validate_list_group(to_name)
    if not clean_from:
        raise ValidationError("from is required")
    if not clean_to:
        raise ValidationError("to is required")
    with conn:
        cursor = conn.execute(
            "UPDATE tasks SET list_group = ? WHERE list_group = ?", (clean_to, clean_from)
        )
        count = cursor.rowcount
    return int(count) if count and count > 0 else 0


# ---------- Search ----------
#
# Every word in the query must match somewhere in title, notes, list_group or due_date
# (case-insensitive). Title matches rank above matches found only in another field.
# Read-only; never changes a task.

SEARCH_FIELDS = ("title", "notes", "list_group", "due_date")
SEARCH_STATUS_RANK = {"open": 0, "later": 1, "done": 2, "dropped": 3}


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _search_section(task: dict[str, Any], today: str) -> tuple[str, str]:
    status = task["status"]
    if status == "open":
        if task["must_do"]:
            return "focus", "Daily focus"
        return "next", "Up next"
    if status == "later":
        return "later", "Later"
    if status == "done":
        closed_at = task.get("closed_at")
        if closed_at:
            day = _parse_timestamp(closed_at).astimezone(EASTERN).date().isoformat()
            if day == today:
                return "done_today", "Done today"
        return "done_earlier", "Done"
    return "archive", "Archive"


def _notes_snippet(notes: Any, lowered_words: list[str], context: int = 28) -> str | None:
    if not notes:
        return None
    lower = notes.lower()
    for word in lowered_words:
        index = lower.find(word)
        if index == -1:
            continue
        start = max(0, index - context)
        end = min(len(notes), index + len(word) + context)
        prefix = "..." if start > 0 else ""
        suffix = "..." if end < len(notes) else ""
        return f"{prefix}{notes[start:end].strip()}{suffix}"
    return None


def search_tasks(conn: sqlite3.Connection, query: Any, limit: int = 20) -> list[dict[str, Any]]:
    """Search every task for text in title, notes, list_group or due_date.

    The query is split on whitespace into words. Every word must match somewhere in one
    of those fields (case-insensitive). Results with a title match are ranked above
    results that matched only in another field. Read-only; never changes a task.
    """
    if not isinstance(query, str):
        return []
    text = query.strip()
    if not text:
        return []
    if isinstance(limit, bool) or not isinstance(limit, int):
        limit = 20
    limit = max(1, min(limit, 50))
    words = text.split()
    clauses: list[str] = []
    params: list[str] = []
    for word in words:
        pattern = f"%{_escape_like(word)}%"
        field_clause = " OR ".join(f"{field} LIKE ? ESCAPE '\\'" for field in SEARCH_FIELDS)
        clauses.append(f"({field_clause})")
        params.extend([pattern] * len(SEARCH_FIELDS))
    sql = f"SELECT * FROM tasks WHERE {' AND '.join(clauses)}"
    rows = conn.execute(sql, params).fetchall()
    today = today_string()
    lowered_words = [word.lower() for word in words]
    ranked = []
    for row in rows:
        task = row_to_task(row)
        title_lower = (task["title"] or "").lower()
        title_matches = all(word in title_lower for word in lowered_words)
        section, section_label = _search_section(task, today)
        item = {
            "id": task["id"],
            "title": task["title"],
            "status": task["status"],
            "section": section,
            "section_label": section_label,
            "must_do": bool(task["must_do"]),
            "list_group": task.get("list_group"),
            "due_date": task.get("due_date"),
            "created_at": task.get("created_at"),
            "closed_at": task.get("closed_at"),
            "notes_snippet": _notes_snippet(task.get("notes"), lowered_words),
        }
        rank = (0 if title_matches else 1, SEARCH_STATUS_RANK.get(task["status"], 9), -int(task["id"]))
        ranked.append((rank, item))
    ranked.sort(key=lambda entry: entry[0])
    return [item for _, item in ranked[:limit]]


# ---------- Subtasks ----------
#
# Checklist items inside a task. Delete is soft (deleted_at set); restore clears it.
# Promoting a subtask creates a new top-level task and marks the subtask done (not
# deleted), linked via promoted_task_id, so the checklist keeps a record of what became
# its own task.

SUBTASK_EDIT_FIELDS = {"title", "done", "owner", "due_date", "notes"}


def _validate_owner(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError("owner must be text")
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > 80:
        raise ValidationError("owner must be 80 characters or fewer")
    return cleaned


def row_to_subtask(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["done"] = bool(item["done"])
    return item


def get_subtask(conn: sqlite3.Connection, subtask_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM subtasks WHERE id = ?", (subtask_id,)).fetchone()
    if row is None:
        raise TaskNotFoundError("subtask not found")
    return row_to_subtask(row)


def list_subtasks(conn: sqlite3.Connection, task_id: int, include_deleted: bool = False) -> list[dict[str, Any]]:
    get_task(conn, task_id)
    if include_deleted:
        rows = conn.execute(
            "SELECT * FROM subtasks WHERE task_id = ? ORDER BY position, id", (task_id,)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM subtasks WHERE task_id = ? AND deleted_at IS NULL ORDER BY position, id",
            (task_id,),
        ).fetchall()
    return [row_to_subtask(row) for row in rows]


def subtask_counts(conn: sqlite3.Connection, task_id: int) -> tuple[int, int]:
    row = conn.execute(
        "SELECT COUNT(*) AS total, COALESCE(SUM(done), 0) AS done FROM subtasks "
        "WHERE task_id = ? AND deleted_at IS NULL",
        (task_id,),
    ).fetchone()
    return int(row["total"]), int(row["done"])


def next_subtask_position(conn: sqlite3.Connection, task_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(position), 0) + 1 AS next FROM subtasks WHERE task_id = ?", (task_id,)
    ).fetchone()
    return int(row["next"])


def create_subtask(
    conn: sqlite3.Connection,
    task_id: int,
    title: Any,
    *,
    owner: Any = None,
    due_date: Any = None,
    notes: Any = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    get_task(conn, task_id)
    clean_title = _validate_title(title)
    clean_owner = _validate_owner(owner)
    clean_due = _validate_date(due_date, "due_date", allow_none=True)
    clean_notes = _validate_notes(notes)
    timestamp = utc_timestamp(now or utc_now())
    position = next_subtask_position(conn, task_id)
    with conn:
        cursor = conn.execute(
            "INSERT INTO subtasks(task_id, title, owner, due_date, notes, position, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (task_id, clean_title, clean_owner, clean_due, clean_notes, position, timestamp, timestamp),
        )
    return get_subtask(conn, int(cursor.lastrowid))


def update_subtask(
    conn: sqlite3.Connection, subtask_id: int, payload: dict[str, Any], now: datetime | None = None
) -> dict[str, Any]:
    get_subtask(conn, subtask_id)
    if not payload or set(payload) - SUBTASK_EDIT_FIELDS:
        raise ValidationError("request contains unknown fields")
    fields: list[str] = []
    values: list[Any] = []
    if "title" in payload:
        fields.append("title = ?")
        values.append(_validate_title(payload["title"]))
    if "owner" in payload:
        fields.append("owner = ?")
        values.append(_validate_owner(payload["owner"]))
    if "due_date" in payload:
        fields.append("due_date = ?")
        values.append(_validate_date(payload["due_date"], "due_date", allow_none=True))
    if "notes" in payload:
        fields.append("notes = ?")
        values.append(_validate_notes(payload["notes"]))
    timestamp = utc_timestamp(now or utc_now())
    if "done" in payload:
        value = payload["done"]
        if type(value) is not bool:
            raise ValidationError("done must be true or false")
        fields.append("done = ?")
        values.append(int(value))
        fields.append("completed_at = ?")
        values.append(timestamp if value else None)
    fields.append("updated_at = ?")
    values.append(timestamp)
    values.append(subtask_id)
    set_clause = ", ".join(fields)
    with conn:
        conn.execute(f"UPDATE subtasks SET {set_clause} WHERE id = ?", values)
    return get_subtask(conn, subtask_id)


def reorder_subtasks(conn: sqlite3.Connection, task_id: int, ids: Any) -> list[int]:
    get_task(conn, task_id)
    if not isinstance(ids, list) or not ids:
        raise ValidationError("ids must be a non-empty list")
    if any(isinstance(value, bool) or not isinstance(value, int) for value in ids):
        raise ValidationError("ids must be integers")
    wanted = [int(value) for value in ids]
    if len(wanted) != len(set(wanted)):
        raise ValidationError("ids must not repeat")
    current_rows = conn.execute(
        "SELECT id FROM subtasks WHERE task_id = ? AND deleted_at IS NULL ORDER BY position, id",
        (task_id,),
    ).fetchall()
    current_ids = {int(row["id"]) for row in current_rows}
    if set(wanted) != current_ids:
        raise ValidationError("ids must match the task's current subtasks exactly")
    with conn:
        for rank, subtask_id in enumerate(wanted, start=1):
            conn.execute("UPDATE subtasks SET position = ? WHERE id = ?", (rank, subtask_id))
    return wanted


def delete_subtask(conn: sqlite3.Connection, subtask_id: int, now: datetime | None = None) -> dict[str, Any]:
    current = get_subtask(conn, subtask_id)
    if current["deleted_at"] is not None:
        return current
    timestamp = utc_timestamp(now or utc_now())
    with conn:
        conn.execute(
            "UPDATE subtasks SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (timestamp, timestamp, subtask_id),
        )
    return get_subtask(conn, subtask_id)


def restore_subtask(conn: sqlite3.Connection, subtask_id: int, now: datetime | None = None) -> dict[str, Any]:
    current = get_subtask(conn, subtask_id)
    if current["deleted_at"] is None:
        return current
    timestamp = utc_timestamp(now or utc_now())
    with conn:
        conn.execute(
            "UPDATE subtasks SET deleted_at = NULL, updated_at = ? WHERE id = ?",
            (timestamp, subtask_id),
        )
    return get_subtask(conn, subtask_id)


def promote_subtask(
    conn: sqlite3.Connection, subtask_id: int, now: datetime | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Create a new top-level task from a subtask. The subtask is marked done (not
    deleted) and linked via promoted_task_id, so the checklist keeps a record of what
    became its own task."""
    sub = get_subtask(conn, subtask_id)
    if sub["deleted_at"] is not None:
        raise TaskNotFoundError("subtask not found")
    parent = get_task(conn, sub["task_id"])
    current = now or utc_now()
    try:
        new_task, _conflict = create_task(
            conn,
            sub["title"],
            notes=sub.get("notes"),
            plan_date=parent["plan_date"],
            due_date=sub.get("due_date"),
            later=parent["status"] == "later",
            now=current,
            commit=False,
        )
        timestamp = utc_timestamp(current)
        conn.execute(
            "UPDATE subtasks SET done = 1, completed_at = ?, updated_at = ?, promoted_task_id = ? WHERE id = ?",
            (timestamp, timestamp, new_task["id"], subtask_id),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return get_subtask(conn, subtask_id), get_task(conn, new_task["id"])
