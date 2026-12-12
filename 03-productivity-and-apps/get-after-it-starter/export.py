"""Atomic daily brief export."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import db
from intake import load_config

EASTERN = ZoneInfo("America/New_York")


def build_summary(conn, now: datetime | None = None) -> dict[str, Any]:
    current = now or db.utc_now()
    today = db.today_string(current)
    yesterday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    header = db.today_snapshot(conn, current)["header"]
    must_rows = conn.execute(
        "SELECT title, status, position, id FROM tasks "
        "WHERE plan_date = ? AND must_do = 1 AND status IN ('open', 'done') "
        "ORDER BY sort_order, position, id",
        (today,),
    ).fetchall()
    other_rows = conn.execute(
        "SELECT title FROM tasks WHERE plan_date = ? AND status = 'open' AND must_do = 0 "
        "ORDER BY sort_order, position, id",
        (today,),
    ).fetchall()
    stale_rows = conn.execute(
        "SELECT title, rollover_count FROM tasks "
        "WHERE plan_date = ? AND status = 'open' AND rollover_count >= 3 "
        "ORDER BY sort_order, position, id",
        (today,),
    ).fetchall()
    closed_yesterday = db.closed_titles(conn, yesterday)
    open_today = int(
        conn.execute(
            "SELECT COUNT(*) AS count FROM tasks WHERE plan_date = ? AND status = 'open'",
            (today,),
        ).fetchone()["count"]
    )
    unparsed = int(
        conn.execute("SELECT COUNT(*) AS count FROM intake WHERE status = 'unparsed'").fetchone()["count"]
    )
    must_dos = [
        {"title": str(row["title"]), "done": row["status"] == "done"}
        for row in must_rows
    ]
    other_titles = [str(row["title"]) for row in other_rows]
    stale = [
        {"title": str(row["title"]), "rollover_count": int(row["rollover_count"])}
        for row in stale_rows
    ]
    return {
        "date": today,
        "must_dos": must_dos,
        "other_today": other_titles,
        "closed_yesterday": closed_yesterday,
        "counts": {
            "must_done": int(header["must_done"]),
            "must_total": int(header["must_total"]),
            "other_today": len(other_titles),
            "closed_yesterday": len(closed_yesterday),
            "open_today": open_today,
            "rolled_stale": len(stale),
        },
        "rolled_stale": stale,
        "unparsed_count": unparsed,
    }


def _atomic_write(path: Path, content: str) -> None:
    temporary = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        raise


def markdown_summary(summary: dict[str, Any]) -> str:
    def short_list(values: list[str], limit: int = 5) -> str:
        if not values:
            return "None."
        visible = values[:limit]
        text = "; ".join(visible)
        remaining = len(values) - len(visible)
        return f"{text}; plus {remaining} more" if remaining else text

    lines = [
        "The Get After It List",
        summary["date"],
        f"Must-dos: {summary['counts']['must_done']} of {summary['counts']['must_total']} done.",
    ]
    must_text = short_list(
        [f"{item['title']} ({'done' if item['done'] else 'open'})" for item in summary["must_dos"]]
    )
    lines.append(f"Must-do items: {must_text}")
    lines.append(f"Other today: {short_list(summary['other_today'])}")
    lines.append(f"Closed yesterday: {short_list(summary['closed_yesterday'])}")
    stale_text = short_list(
        [f"{item['title']} rolled {item['rollover_count']}x" for item in summary["rolled_stale"]]
    )
    lines.append(f"Rolled or stale: {stale_text}")
    lines.append(f"Open today: {summary['counts']['open_today']}.")
    lines.append(f"Unparsed notes: {summary['unparsed_count']}.")
    return "\n".join(lines[:12]) + "\n"


def write_exports(
    home: str | os.PathLike[str] | None = None,
    now: datetime | None = None,
    conn=None,
    read_only: bool = False,
) -> dict[str, Any]:
    current = now or db.utc_now()
    own_connection = conn is None
    if own_connection and read_only:
        root = db.runtime_home(home)
        path = db.database_path(root)
        if not path.is_file():
            raise FileNotFoundError(f"database not found: {path}")
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        (root / "exports" / "history").mkdir(parents=True, exist_ok=True)
    elif own_connection:
        root = db.ensure_runtime(home)
        config = load_config(root)
        path = db.initialize(root, config["must_do_cap"])
        conn = db.connect(path)
    else:
        root = db.ensure_runtime(home)
    try:
        if own_connection and not read_only:
            db.run_rollover(conn, current)
        summary = build_summary(conn, current)
        json_text = json.dumps(summary, indent=2, sort_keys=True) + "\n"
        export_dir = root / "exports"
        _atomic_write(export_dir / "today-summary.json", json_text)
        _atomic_write(export_dir / "today-summary.md", markdown_summary(summary))
        history = export_dir / "history" / f"{summary['date']}.json"
        if not history.exists():
            _atomic_write(history, json_text)
        return summary
    finally:
        if own_connection:
            conn.close()


if __name__ == "__main__":
    write_exports()
