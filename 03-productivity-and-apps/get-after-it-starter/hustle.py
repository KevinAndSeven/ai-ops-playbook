"""Hustle tab storage and validation.

Tracks side projects: a lifecycle status, a next step, money in and out, free-form notes, and an
optional one-line pitch, financial model and leading metric. Always on, no feature flag: the
schema is created lazily on first use (see ensure_schema), the same way the rest of this app adds
a table the first time it is needed, and every column is additive so an existing database is
never rewritten.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import db


STATUSES = ("Working", "Building", "Backlog", "Archived")
STALE_DAYS = 7
ONE_LINER_MAX = 240
UNIT_LABEL_MAX = 120
YEAR1_NOTES_MAX = 2000
LEADING_METRIC_NAME_MAX = 120
LEADING_METRIC_UNIT_MAX = 120
# field -> may it be negative. Dollar fields other than margin/net profit, and the unit count,
# must be zero or greater.
FINANCIAL_FIELDS = {
    "unit_price": False,
    "unit_cost": False,
    "unit_margin": True,
    "target_units": False,
    "year1_revenue": False,
    "year1_net_profit": True,
}
FINANCIAL_NUMERIC_FIELDS_TUPLE = tuple(FINANCIAL_FIELDS)
FINANCIAL_TEXT_FIELDS = {
    "unit_label": UNIT_LABEL_MAX,
    "year1_notes": YEAR1_NOTES_MAX,
}
FINANCIAL_FIELDS_TUPLE = FINANCIAL_NUMERIC_FIELDS_TUPLE + tuple(FINANCIAL_TEXT_FIELDS)
# Flat top-level aliases for financial_model's numeric sub-fields, e.g. {"unit_price": 149}
# instead of {"financial_model": {"unit_price": 149}}. Folded into financial_model before
# validation. Text sub-fields (unit_label, year1_notes) have no flat alias.
FINANCIAL_FLAT_ALIASES = FINANCIAL_NUMERIC_FIELDS_TUPLE
LEADING_METRIC_FIELDS_TUPLE = ("name", "current", "year1_target", "unit")

SCHEMA = """
CREATE TABLE IF NOT EXISTS hustles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    status TEXT NOT NULL DEFAULT 'Backlog'
        CHECK (status IN ('Working','Building','Backlog','Archived')),
    pre_archive_status TEXT,
    status_line TEXT,
    next_step TEXT,
    next_step_due TEXT,
    owner TEXT,
    blocker TEXT,
    cash_in_cents INTEGER DEFAULT NULL CHECK (cash_in_cents IS NULL OR cash_in_cents >= 0),
    cash_out_cents INTEGER DEFAULT NULL CHECK (cash_out_cents IS NULL OR cash_out_cents >= 0),
    notes TEXT,
    one_liner TEXT,
    financial_model_json TEXT,
    leading_metric_json TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hustle_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class HustleError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def ensure_schema(conn: Any) -> None:
    with conn:
        conn.executescript(SCHEMA)


def seed_path() -> Path:
    return db.APP_ROOT / "sample_data" / "hustle" / "seed.json"


def _validation(message: str) -> HustleError:
    return HustleError(400, message)


def _parse_timestamp(value: str) -> datetime:
    text = value
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _now(value: datetime | None = None) -> datetime:
    current = value or db.utc_now()
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current


def _clean_text(value: Any, field: str, maximum: int, *, nullable: bool = True) -> str | None:
    if value is None:
        if nullable:
            return None
        raise _validation(f"{field} must be text")
    if not isinstance(value, str):
        raise _validation(f"{field} must be text")
    cleaned = value.strip()
    if not cleaned:
        if nullable:
            return None
        raise _validation(f"{field} is required")
    if len(cleaned) > maximum:
        raise _validation(f"{field} must be {maximum} characters or fewer")
    return cleaned


def _name(value: Any) -> str:
    if not isinstance(value, str):
        raise _validation("name must be text")
    cleaned = " ".join(value.split())
    if not cleaned:
        raise _validation("name is required")
    if len(cleaned) > 120:
        raise _validation("name must be 120 characters or fewer")
    return cleaned


def _status(value: Any) -> str:
    if not isinstance(value, str) or value not in STATUSES:
        raise _validation("status must be Working, Building, Backlog, or Archived")
    return value


def _due(value: Any) -> str | None:
    if value is None or value == "":
        return None
    try:
        return db._validate_date(value, "next_step_due", allow_none=True)
    except db.ValidationError as exc:
        raise _validation(str(exc))


def _notes(value: Any) -> str | None:
    try:
        return db._validate_notes(value)
    except db.ValidationError as exc:
        raise _validation(str(exc))


def _money(value: Any, field: str) -> int | None:
    """Dollars to integer cents. None or "" means unknown and is stored as NULL."""
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, bool):
        raise _validation(f"{field} must be a non-negative dollar amount or null")
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError):
        raise _validation(f"{field} must be a non-negative dollar amount")
    if not amount.is_finite() or amount < 0 or amount > Decimal("1000000000"):
        raise _validation(f"{field} must be between 0 and 1000000000 dollars")
    cents = (amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(cents)


def _financial_number(value: Any, field: str, *, allow_negative: bool = False) -> float | None:
    """A dollar amount or unit count. None or "" means unknown. "$1,200" style text is accepted."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise _validation(f"{field} must be a number or null")
    cleaned: Any = value
    if isinstance(cleaned, str):
        cleaned = cleaned.strip()
        if not cleaned:
            return None
        if cleaned.startswith("$"):
            cleaned = cleaned[1:].strip()
        cleaned = cleaned.replace(",", "")
    try:
        amount = Decimal(str(cleaned))
    except (InvalidOperation, AttributeError):
        raise _validation(f"{field} must be a number or null")
    if not amount.is_finite():
        raise _validation(f"{field} must be a number or null")
    if not allow_negative and amount < 0:
        raise _validation(f"{field} must be zero or greater")
    if abs(amount) > Decimal("1000000000"):
        raise _validation(f"{field} must be between -1000000000 and 1000000000")
    return float(amount)


def _metric_value(value: Any, field: str) -> float | str | None:
    """A leading-metric current/target value: a number, free text (e.g. "12k"), or null."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise _validation(f"{field} must be a number, text, or null")
    if isinstance(value, (int, float)):
        if not Decimal(str(value)).is_finite():
            raise _validation(f"{field} must be a finite number")
        return float(value)
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > 40:
            raise _validation(f"{field} must be 40 characters or fewer")
        try:
            return float(cleaned)
        except ValueError:
            return cleaned
    raise _validation(f"{field} must be a number, text, or null")


def _financial_model_partial(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise _validation("financial_model must be an object or null")
    unknown = set(payload) - set(FINANCIAL_FIELDS) - set(FINANCIAL_TEXT_FIELDS)
    if unknown:
        raise _validation("financial_model contains unknown fields")
    result: dict[str, Any] = {}
    for key, allow_negative in FINANCIAL_FIELDS.items():
        if key in payload:
            result[key] = _financial_number(payload[key], f"financial_model.{key}", allow_negative=allow_negative)
    for key, maximum in FINANCIAL_TEXT_FIELDS.items():
        if key in payload:
            result[key] = _clean_text(payload[key], f"financial_model.{key}", maximum)
    return result


def _leading_metric_partial(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise _validation("leading_metric must be an object or null")
    unknown = set(payload) - set(LEADING_METRIC_FIELDS_TUPLE)
    if unknown:
        raise _validation("leading_metric contains unknown fields")
    result: dict[str, Any] = {}
    if "name" in payload:
        result["name"] = _clean_text(payload["name"], "leading_metric.name", LEADING_METRIC_NAME_MAX)
    if "current" in payload:
        result["current"] = _metric_value(payload["current"], "leading_metric.current")
    if "year1_target" in payload:
        result["year1_target"] = _metric_value(payload["year1_target"], "leading_metric.year1_target")
    if "unit" in payload:
        result["unit"] = _clean_text(payload["unit"], "leading_metric.unit", LEADING_METRIC_UNIT_MAX)
    return result


def _merge_profile_json(existing_json: str | None, change: dict[str, Any] | None, allowed: tuple[str, ...]) -> str | None:
    """Merge a partial financial_model/leading_metric change onto the stored JSON.

    change is None when the whole field should be cleared. Otherwise it is a dict of the
    sub-fields that were sent; a sub-field explicitly set to None clears just that value, and an
    omitted sub-field keeps whatever was already stored. Returns None once every value is None.
    """
    if change is None:
        return None
    current: dict[str, Any] = {}
    if existing_json:
        try:
            loaded = json.loads(existing_json)
        except (TypeError, ValueError):
            loaded = None
        if isinstance(loaded, dict):
            current = loaded
    merged = {key: current.get(key) for key in allowed}
    merged.update({key: value for key, value in change.items() if key in allowed})
    if all(value is None for value in merged.values()):
        return None
    return json.dumps(merged, sort_keys=True)


def _clean_number(value: Any) -> Any:
    """A whole-number float reads as an int (149.0 -> 149). Text and None pass through."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return int(value) if float(value).is_integer() else value
    return value


def _financial_model_view(raw_json: str | None) -> dict[str, Any] | None:
    if not raw_json:
        return None
    try:
        data = json.loads(raw_json)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    result = {key: _clean_number(data.get(key)) for key in FINANCIAL_NUMERIC_FIELDS_TUPLE}
    if result.get("unit_margin") is None and result.get("unit_price") is not None and result.get("unit_cost") is not None:
        result["unit_margin"] = _clean_number(result["unit_price"] - result["unit_cost"])
    for key in FINANCIAL_TEXT_FIELDS:
        result[key] = data.get(key)
    return result


def _leading_metric_view(raw_json: str | None) -> dict[str, Any] | None:
    if not raw_json:
        return None
    try:
        data = json.loads(raw_json)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return {key: _clean_number(data.get(key)) for key in LEADING_METRIC_FIELDS_TUPLE}


def _fold_financial_aliases(payload: dict[str, Any]) -> dict[str, Any]:
    """Flat top-level fields such as unit_price fold into financial_model before validation."""
    normalized = dict(payload)
    flat = {key: normalized.pop(key) for key in FINANCIAL_FLAT_ALIASES if key in normalized}
    if not flat:
        return normalized
    existing = normalized.get("financial_model")
    if existing is not None:
        if not isinstance(existing, dict):
            raise _validation("financial_model must be an object or null")
        for key, value in flat.items():
            if key in existing and existing[key] != value:
                raise _validation(f"{key} and financial_model.{key} disagree")
        merged = dict(existing)
        merged.update(flat)
        normalized["financial_model"] = merged
    else:
        normalized["financial_model"] = flat
    return normalized


def _validate_payload(payload: Any, *, create: bool) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise _validation("request body must be a JSON object")

    allowed = {
        "name",
        "status",
        "status_line",
        "next_step",
        "next_step_due",
        "owner",
        "blocker",
        "cash_in",
        "cash_out",
        "notes",
        "one_liner",
        "financial_model",
        "leading_metric",
    }
    payload = _fold_financial_aliases(payload)
    unknown = set(payload) - allowed
    if unknown:
        raise _validation("request contains unknown fields")
    if create and "name" not in payload:
        raise _validation("name is required")
    if not create and not payload:
        raise _validation("request body must not be empty")

    result: dict[str, Any] = {}
    if "name" in payload:
        result["name"] = _name(payload["name"])
    if "status" in payload:
        result["status"] = _status(payload["status"])
    for field, maximum in (
        ("status_line", 200),
        ("next_step", 200),
        ("owner", 80),
        ("blocker", 200),
    ):
        if field in payload:
            result[field] = _clean_text(payload[field], field, maximum)
    if "next_step_due" in payload:
        result["next_step_due"] = _due(payload["next_step_due"])
    if "cash_in" in payload:
        result["cash_in_cents"] = _money(payload["cash_in"], "cash_in")
    if "cash_out" in payload:
        result["cash_out_cents"] = _money(payload["cash_out"], "cash_out")
    if "notes" in payload:
        result["notes"] = _notes(payload["notes"])
    if "one_liner" in payload:
        result["one_liner"] = _clean_text(payload["one_liner"], "one_liner", ONE_LINER_MAX)
    if "financial_model" in payload:
        raw = payload["financial_model"]
        result["financial_model"] = None if raw is None else _financial_model_partial(raw)
    if "leading_metric" in payload:
        raw = payload["leading_metric"]
        result["leading_metric"] = None if raw is None else _leading_metric_partial(raw)
    return result


def _row(conn: Any, hustle_id: int) -> Any:
    try:
        value = int(hustle_id)
    except (TypeError, ValueError):
        raise HustleError(404, "Hustle not found.")
    row = conn.execute("SELECT * FROM hustles WHERE id = ?", (value,)).fetchone()
    if row is None:
        raise HustleError(404, "Hustle not found.")
    return row


def _dollars(cents: int | None) -> float | None:
    if cents is None:
        return None
    return round(int(cents) / 100, 2)


def _item(row: Any, now: datetime | None = None) -> dict[str, Any]:
    current = _now(now)
    updated = _parse_timestamp(str(row["updated_at"]))
    age_seconds = max(0, int((current.astimezone(timezone.utc) - updated).total_seconds()))
    age_days = age_seconds // 86400
    stale = age_seconds > STALE_DAYS * 86400
    blocker = (row["blocker"] or "").strip()
    status = str(row["status"])
    pre_archive = row["pre_archive_status"]
    restore_status = None
    if status == "Archived":
        restore_status = pre_archive if pre_archive in STATUSES else "Backlog"
    today = db.today_string(current)
    due = row["next_step_due"]

    return {
        "id": int(row["id"]),
        "name": row["name"],
        "status": status,
        "restore_status": restore_status,
        "status_line": row["status_line"],
        "next_step": row["next_step"],
        "next_step_due": due,
        "owner": row["owner"],
        "blocker": row["blocker"],
        "cash_in": _dollars(row["cash_in_cents"]),
        "cash_out": _dollars(row["cash_out_cents"]),
        "net": (
            None
            if row["cash_in_cents"] is None or row["cash_out_cents"] is None
            else _dollars(row["cash_in_cents"] - row["cash_out_cents"])
        ),
        "notes": row["notes"],
        "one_liner": row["one_liner"],
        "financial_model": _financial_model_view(row["financial_model_json"]),
        "leading_metric": _leading_metric_view(row["leading_metric_json"]),
        "sort_order": int(row["sort_order"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "last_updated": row["updated_at"],
        "blocked": bool(blocker),
        "stale": stale,
        "age_days": age_days,
        "due_overdue": bool(due and due < today and status != "Archived"),
    }


# Focus order: Working, then Building, then Backlog, then Archived last (Archived is excluded
# from the main list by the page, but is still sorted to the end here so the full "hustles" list
# stays group-major and a client that doesn't special-case it still sees something sane).
STATUS_RANK = {status: rank for rank, status in enumerate(STATUSES)}


def list_hustles(conn: Any, now: datetime | None = None) -> dict[str, Any]:
    mode = _sort_mode(conn)
    rows = conn.execute("SELECT * FROM hustles").fetchall()
    items = [_item(row, now) for row in rows]
    if mode == "manual":
        items.sort(key=lambda item: (STATUS_RANK.get(item["status"], 9), item["sort_order"], item["id"]))
    else:
        items.sort(
            key=lambda item: (
                STATUS_RANK.get(item["status"], 9),
                not item["blocked"],
                item["updated_at"],
                item["id"],
            )
        )

    active = [item for item in items if item["status"] != "Archived"]
    archived = [item for item in items if item["status"] == "Archived"]

    return {
        "hustles": items,
        "sort_mode": mode,
        "statuses": list(STATUSES),
        "stale_days": STALE_DAYS,
        # blocked/stale/total count only non-archived hustles; archived is reported separately.
        "counts": {
            "working": sum(1 for item in active if item["status"] == "Working"),
            "building": sum(1 for item in active if item["status"] == "Building"),
            "backlog": sum(1 for item in active if item["status"] == "Backlog"),
            "archived": len(archived),
            "total": len(active),
            "blocked": sum(1 for item in active if item["blocked"]),
            "stale": sum(1 for item in active if item["stale"]),
        },
    }


def get_hustle(conn: Any, hustle_id: int) -> dict[str, Any]:
    return {"hustle": _item(_row(conn, hustle_id))}


def _check_duplicate(conn: Any, name: str, exclude_id: int | None = None) -> None:
    if exclude_id is None:
        row = conn.execute(
            "SELECT id FROM hustles WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT id FROM hustles WHERE name = ? COLLATE NOCASE AND id != ?",
            (name, exclude_id),
        ).fetchone()
    if row is not None:
        raise HustleError(409, "A hustle with that name already exists.")


def create_hustle(
    conn: Any,
    payload: dict[str, Any],
    now: datetime | None = None,
) -> dict[str, Any]:
    values = _validate_payload(payload, create=True)
    current = db.utc_timestamp(_now(now))
    _check_duplicate(conn, values["name"])
    row = conn.execute(
        "SELECT COALESCE(MAX(sort_order), 0) + 1 AS next FROM hustles"
    ).fetchone()
    sort_order = int(row["next"])
    status = values.get("status", "Backlog")
    financial_json = (
        _merge_profile_json(None, values["financial_model"], FINANCIAL_FIELDS_TUPLE)
        if "financial_model" in values else None
    )
    leading_json = (
        _merge_profile_json(None, values["leading_metric"], LEADING_METRIC_FIELDS_TUPLE)
        if "leading_metric" in values else None
    )
    with conn:
        cursor = conn.execute(
            """
            INSERT INTO hustles
                (name, status, status_line, next_step, next_step_due, owner,
                 blocker, cash_in_cents, cash_out_cents, notes, sort_order,
                 one_liner, financial_model_json, leading_metric_json,
                 created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                values["name"],
                status,
                values.get("status_line"),
                values.get("next_step"),
                values.get("next_step_due"),
                values.get("owner"),
                values.get("blocker"),
                values.get("cash_in_cents"),
                values.get("cash_out_cents"),
                values.get("notes"),
                sort_order,
                values.get("one_liner"),
                financial_json,
                leading_json,
                current,
                current,
            ),
        )
        return {"hustle": _item(_row(conn, cursor.lastrowid), _now(now))}


def update_hustle(
    conn: Any,
    hustle_id: int,
    payload: dict[str, Any],
    now: datetime | None = None,
) -> dict[str, Any]:
    values = _validate_payload(payload, create=False)
    existing = _row(conn, hustle_id)
    if "name" in values:
        _check_duplicate(conn, values["name"], int(existing["id"]))

    updates = dict(values)
    if "financial_model" in updates:
        updates["financial_model_json"] = _merge_profile_json(
            existing["financial_model_json"], updates.pop("financial_model"), FINANCIAL_FIELDS_TUPLE
        )
    if "leading_metric" in updates:
        updates["leading_metric_json"] = _merge_profile_json(
            existing["leading_metric_json"], updates.pop("leading_metric"), LEADING_METRIC_FIELDS_TUPLE
        )
    if "status" in updates:
        new_status = updates["status"]
        old_status = existing["status"]
        if new_status == "Archived" and old_status != "Archived":
            # Remember where it came from, so a Restore control can put it back without the
            # caller having to know or send the prior status.
            updates["pre_archive_status"] = old_status
        elif old_status == "Archived" and new_status != "Archived":
            updates["pre_archive_status"] = None
    if not updates:
        raise _validation("request body must not be empty")
    updates["updated_at"] = db.utc_timestamp(_now(now))
    assignments = ", ".join(f"{field} = ?" for field in updates)
    parameters = list(updates.values()) + [int(existing["id"])]

    with conn:
        conn.execute(
            f"UPDATE hustles SET {assignments} WHERE id = ?",
            parameters,
        )
        return {"hustle": _item(_row(conn, hustle_id), _now(now))}


def set_notes(
    conn: Any,
    hustle_id: int,
    payload: dict[str, Any],
    now: datetime | None = None,
) -> dict[str, Any]:
    _row(conn, hustle_id)
    if not isinstance(payload, dict):
        raise _validation("request body must be a JSON object")
    if set(payload) == {"notes"}:
        notes = _notes(payload["notes"])
    elif set(payload) == {"add"}:
        addition = payload["add"]
        if not isinstance(addition, str):
            raise _validation("add must be text")
        if len(addition) > 2000:
            raise _validation("add must be 2000 characters or fewer")
        existing = conn.execute(
            "SELECT notes FROM hustles WHERE id = ?", (int(hustle_id),)
        ).fetchone()["notes"]
        stamp = _now(now).astimezone(db.EASTERN).strftime("%Y-%m-%d %H:%M ET")
        line = f"{stamp}: {addition}"
        notes = f"{existing}\n\n{line}" if existing else line
        notes = _notes(notes)
    else:
        raise _validation("exactly one of notes or add is required")

    with conn:
        conn.execute(
            "UPDATE hustles SET notes = ?, updated_at = ? WHERE id = ?",
            (notes, db.utc_timestamp(_now(now)), int(hustle_id)),
        )
        return {"hustle": _item(_row(conn, hustle_id), _now(now))}


def reorder(conn: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Reorder within one status group only.

    A drag can never silently change a hustle's status: ids must be exactly the hustles that
    currently have the given status, so the request is rejected (and nothing is written) if the
    caller's idea of that group is out of date. sort_order is only ever compared within a status
    group (list_hustles sorts by status first), so renumbering one group's ids 1..N here never
    needs to touch any other group's rows.
    """
    if not isinstance(payload, dict) or set(payload) != {"status", "ids"}:
        raise _validation("status and ids are required")
    status = payload["status"]
    if status not in ("Working", "Building", "Backlog"):
        raise _validation("status must be Working, Building, or Backlog")
    ids = payload["ids"]
    if not isinstance(ids, list) or any(isinstance(value, bool) for value in ids):
        raise _validation("ids must be a list")
    try:
        parsed = [int(value) for value in ids]
    except (TypeError, ValueError):
        raise _validation("ids must be a list of integers")

    rows = conn.execute("SELECT id FROM hustles WHERE status = ?", (status,)).fetchall()
    expected = {int(row["id"]) for row in rows}
    if len(parsed) != len(expected) or set(parsed) != expected or len(set(parsed)) != len(parsed):
        raise _validation("ids must contain every hustle with this status exactly once")

    with conn:
        for order, hustle_id in enumerate(parsed, start=1):
            conn.execute(
                "UPDATE hustles SET sort_order = ? WHERE id = ?",
                (order, hustle_id),
            )
        conn.execute(
            """
            INSERT INTO hustle_meta(key, value) VALUES ('sort_mode', 'manual')
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """
        )
    return list_hustles(conn)


def set_sort_mode(conn: Any, payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict) or set(payload) != {"mode"}:
        raise _validation("mode is required")
    mode = payload["mode"]
    if mode not in {"auto", "manual"}:
        raise _validation("mode must be auto or manual")
    with conn:
        conn.execute(
            """
            INSERT INTO hustle_meta(key, value) VALUES ('sort_mode', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (mode,),
        )
    return list_hustles(conn)


def _sort_mode(conn: Any) -> str:
    row = conn.execute(
        "SELECT value FROM hustle_meta WHERE key = 'sort_mode'"
    ).fetchone()
    return str(row["value"]) if row else "auto"


def seed_from_file(conn: Any, path: Path, now: datetime | None = None) -> int:
    """Load sample_data/hustle/seed.json (or another file in the same shape) into an empty table.

    Raises ValueError if the table already has rows, so this never overwrites real data.
    """
    existing = conn.execute("SELECT COUNT(*) AS n FROM hustles").fetchone()["n"]
    if existing:
        raise ValueError("the hustles table is not empty")
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    items = data.get("hustles") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("seed file must be a list of hustles, or an object with a hustles list")
    count = 0
    for item in items:
        if isinstance(item, dict):
            create_hustle(conn, item, now)
            count += 1
    return count


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] != "seed" or len(args) > 2:
        print("usage: python3 hustle.py seed [path]")
        return 1
    path = Path(args[1]) if len(args) == 2 else seed_path()
    home = db.ensure_runtime()
    database = db.initialize(home)
    conn = db.connect(database)
    try:
        ensure_schema(conn)
        try:
            count = seed_from_file(conn, path)
        except ValueError as exc:
            print(f"Seed skipped: {exc}.")
            return 0
        except OSError as exc:
            print(f"Could not read {path}: {exc}")
            return 1
        except json.JSONDecodeError as exc:
            print(f"Invalid JSON in {path}: {exc}")
            return 1
        print(f"Seeded {count} hustles from {path}.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
