"""Rollover calculation and database application."""

from __future__ import annotations

import json
from datetime import date
from typing import Iterable, Mapping, Any


def compute_rollovers(tasks: Iterable[Mapping[str, Any]], today: str | date) -> list[dict[str, Any]]:
    """Return rollover changes without mutating the supplied task records."""
    target = date.fromisoformat(today) if isinstance(today, str) else today
    changes: list[dict[str, Any]] = []
    for task in tasks:
        if task["status"] != "open":
            continue
        old_date = date.fromisoformat(str(task["plan_date"]))
        if old_date >= target:
            continue
        days = max(1, (target - old_date).days)
        changes.append(
            {
                "id": int(task["id"]),
                "old_plan_date": old_date.isoformat(),
                "plan_date": target.isoformat(),
                "days": days,
            }
        )
    return changes


def apply_rollover(conn, today: str | date, timestamp: str) -> int:
    """Apply one idempotent rollover pass and return the changed task count."""
    target = date.fromisoformat(today) if isinstance(today, str) else today
    rows = conn.execute(
        "SELECT id, plan_date, status, must_do FROM tasks "
        "WHERE status = 'open' AND plan_date < ? ORDER BY id",
        (target.isoformat(),),
    ).fetchall()
    changes = compute_rollovers(rows, target)
    must_do_by_id = {int(row["id"]): bool(row["must_do"]) for row in rows}
    changed = 0
    for item in changes:
        cursor = conn.execute(
            "UPDATE tasks SET plan_date = ?, rollover_count = rollover_count + ? "
            "WHERE id = ? AND status = 'open' AND plan_date = ?",
            (
                item["plan_date"],
                item["days"],
                item["id"],
                item["old_plan_date"],
            ),
        )
        if cursor.rowcount != 1:
            continue
        detail = json.dumps(
            {
                "from": item["old_plan_date"],
                "to": item["plan_date"],
                "days": item["days"],
                "must_do": must_do_by_id[item["id"]],
            },
            separators=(",", ":"),
            sort_keys=True,
        )
        conn.execute(
            "INSERT INTO events(task_id, ts, kind, detail) VALUES (?, ?, 'rolled', ?)",
            (item["id"], timestamp, detail),
        )
        changed += 1
    conn.execute(
        "INSERT INTO meta(key, value) VALUES ('last_rollover_date', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (target.isoformat(),),
    )
    conn.commit()
    return changed
