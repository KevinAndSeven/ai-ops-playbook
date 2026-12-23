"""Read-only model scoreboard for The Get After It List.

build_payload() turns data.json into a compact payload for the Scoreboard tab.
Results are cached on the file's mtime and size, so a refresh on disk shows up
on the next request without a restart.
"""

from __future__ import annotations

import json
import math
import re
import sys
import threading
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import db


DATA_NAME = "data.json"
SAMPLE_DATA_PATH = db.APP_ROOT / "sample_data" / "scoreboard" / DATA_NAME
STALE_HOURS = 36
MAX_DESCRIPTION = 240
MAX_TEXT = 400
MAX_CHANGELOG = 6
MAX_CHANGES = 8
MAX_SOURCES = 3
MAX_BENCH_NOTE = 80
MAX_TIER_BASIS = 200

CATEGORY_LABELS = {
    "coding": "Coding",
    "reasoning": "Reasoning",
    "research": "Research",
    "vision": "Vision",
    "long_documents": "Long documents",
    "voice": "Voice",
    "code_review": "Code review",
}
MODEL_LIST_LABELS = {
    "models": None,
    "tts_models": "Text to speech",
    "s2s_models": "Speech to speech",
}
PICK_FIELDS = ("headline_pick", "value_pick", "open_pick", "local_pick")
# Headline benchmark columns in the registry, in display order.
BENCHMARK_FIELDS = (
    ("reasoning_aa_intelligence_index", "AA Intelligence Index"),
    ("coding_frontiercode_2_0", "FrontierCode 2.0"),
    ("coding_terminal_bench_4_1", "Terminal-Bench 4.1 (AA run)"),
    ("reasoning_hle_diamond", "HLE Diamond"),
    ("reasoning_gpqa_diamond", "GPQA Diamond"),
    ("long_context_aa_lcr", "AA Long Context"),
    ("vision_mmmu_pro", "MMMU Pro"),
    ("tool_use_tau3_banking", "Tau3 Banking"),
    ("tool_use_tau2_bench", "Tau2 Bench"),
    ("aa_output_tok_s", "Output tokens per second"),
)
_CHECKED_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:,?\s+(\d{1,2}):(\d{2})\s*([AP]M))?", re.I)
# Benchmark column and tier ids end up as object keys and data attributes on the page.
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")

_LOCK = threading.Lock()
_CACHE: dict[str, Any] = {"key": None, "payload": None}


class ScoreboardError(Exception):
    """User-facing scoreboard error with an HTTP status."""

    def __init__(self, message: str, status: int = 404) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def data_path() -> tuple[Path, bool]:
    """Where to read data.json from: a GAIL_HOME override, else the bundled example.

    Returns (path, is_bundled_example).
    """
    home_path = db.runtime_home() / "scoreboard" / DATA_NAME
    if home_path.is_file():
        return home_path, False
    return SAMPLE_DATA_PATH, True


def _trim(value: Any, limit: int = MAX_TEXT) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    if not text:
        return None
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _finite(value: Any) -> int | float | None:
    """A number that is safe to put in JSON (no NaN or Infinity)."""
    number = _number(value)
    if number is None or not math.isfinite(number):
        return None
    return number


def _links(value: Any, limit: int = MAX_SOURCES) -> list[str]:
    """Only http(s) links are passed on, so the page can turn them into anchors safely."""
    items = [value] if isinstance(value, str) else (value if isinstance(value, list) else [])
    found: list[str] = []
    for item in items:
        if isinstance(item, str) and re.match(r"^https?://\S+$", item.strip()) and item.strip() not in found:
            found.append(item.strip())
        if len(found) >= limit:
            break
    return found


def _first_link(value: Any) -> str | None:
    return (_links(value, 1) or [None])[0]


def parse_checked(text: Any) -> datetime | None:
    """Parse '2026-12-09, 2:10 AM ET' (Eastern). Returns an aware datetime or None."""
    if not isinstance(text, str):
        return None
    match = _CHECKED_RE.match(text.strip())
    if not match:
        return None
    try:
        day = datetime.strptime(match.group(1), "%Y-%m-%d")
    except ValueError:
        return None
    hour, minute = 0, 0
    if match.group(2):
        hour = int(match.group(2)) % 12
        minute = int(match.group(3))
        if match.group(4).upper() == "PM":
            hour += 12
        if minute > 59:
            return None
    return day.replace(hour=hour, minute=minute, tzinfo=db.EASTERN)


def _category_models(category: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for list_key, list_label in MODEL_LIST_LABELS.items():
        for item in category.get(list_key) or []:
            if not isinstance(item, dict):
                continue
            pricing = item.get("pricing") if isinstance(item.get("pricing"), dict) else {}
            row: dict[str, Any] = {
                "model": _trim(item.get("model"), 120),
                "tier": _trim(item.get("tier"), 40),
                "pick_rank": item.get("pick_rank") if isinstance(item.get("pick_rank"), int) else _trim(item.get("pick_rank"), 80),
                "perf_per_dollar_rank": item.get("perf_per_dollar_rank") if isinstance(item.get("perf_per_dollar_rank"), int) else _trim(item.get("perf_per_dollar_rank"), 80),
                "input_per_1m": _number(pricing.get("input_per_1m", item.get("input_per_1m"))),
                "output_per_1m": _number(pricing.get("output_per_1m", item.get("output_per_1m"))),
                "typical_job_usd": _number(pricing.get("typical_job_usd", item.get("typical_job_usd"))),
                "tag": _trim(item.get("tag"), 120),
                "sources": _links(item.get("sources")),
            }
            if list_label:
                row["list"] = list_label
            if _number(pricing.get("per_1m_chars_usd")) is not None:
                row["per_1m_chars_usd"] = pricing["per_1m_chars_usd"]
            if _number(pricing.get("per_min_est_usd")) is not None:
                row["per_min_est_usd"] = pricing["per_min_est_usd"]
            rows.append(row)
    return rows


def _categories(tasks: Any) -> list[dict[str, Any]]:
    found = []
    for key, category in (tasks.items() if isinstance(tasks, dict) else []):
        if not isinstance(category, dict):
            continue
        entry: dict[str, Any] = {
            "key": str(key),
            "label": CATEGORY_LABELS.get(str(key)) or str(key).replace("_", " ").capitalize(),
            "typical_job_assumption": _trim(category.get("typical_job_assumption"), 300),
            "tag": _trim(category.get("tag"), 120),
            "models": _category_models(category),
        }
        for field in PICK_FIELDS:
            entry[field] = _trim(category.get(field), 200)
        found.append(entry)
    return found


def _tier_classes(rows: Any) -> list[dict[str, Any]]:
    """Tier class legend, in data.json order. Missing or malformed input gives an empty list."""
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        tier_id = _trim(row.get("id"), 40)
        if not tier_id or not _ID_RE.match(tier_id) or tier_id in seen:
            continue
        seen.add(tier_id)
        found.append({
            "id": tier_id,
            "label": _trim(row.get("label"), 60) or tier_id,
            "blurb": _trim(row.get("blurb"), 300),
        })
    return found


def _benchmark_columns(rows: Any) -> list[dict[str, Any]]:
    """Benchmark column definitions. Coverage is recomputed from the models in _build, never trusted."""
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        key = _trim(row.get("key"), 40)
        if not key or not _ID_RE.match(key) or key in seen:
            continue
        seen.add(key)
        decimals = row.get("decimals")
        found.append({
            "key": key,
            "label": _trim(row.get("label"), 40) or key,
            "title": _trim(row.get("title"), 120),
            "measures": _trim(row.get("measures")),
            "why": _trim(row.get("why"), 300),
            "source": _first_link(row.get("source")),
            "scale": _trim(row.get("scale"), 20),
            "unit": _trim(row.get("unit"), 10) or "",
            "decimals": decimals if type(decimals) is int and 0 <= decimals <= 6 else None,
            "coverage": 0,
            "models": 0,
        })
    return found


def _bench_note(entry: dict[str, Any]) -> str | None:
    """'#1 of 186, Verified' or 'Claude Code, max reasoning'."""
    parts: list[str] = []
    rank, total = entry.get("rank"), entry.get("of")
    if type(rank) is int:
        parts.append(f"#{rank} of {total}" if type(total) is int else f"#{rank}")
    for field in ("evidence", "agent", "config"):
        text = _trim(entry.get(field), 60)
        if text:
            parts.append(text)
    return _trim(", ".join(parts), MAX_BENCH_NOTE)


def _bench_entry(entry: Any, note: str | None = None) -> dict[str, Any] | None:
    """One benchmark score, or None when there is no finite numeric value."""
    if not isinstance(entry, dict):
        return None
    value = _finite(entry.get("value"))
    if value is None:
        return None
    return {
        "value": value,
        "source": _first_link(entry.get("source")),
        "date": _trim(entry.get("date"), 20),
        "tag": _trim(entry.get("tag"), 40),
        "note": note if note is not None else _bench_note(entry),
    }


def _tier_class(item: dict[str, Any], tier_labels: dict[str, str]) -> dict[str, Any] | None:
    tier_id = _trim(item.get("tier_class"), 40) if isinstance(item.get("tier_class"), str) else None
    if not tier_id or not _ID_RE.match(tier_id):
        return None
    return {
        "id": tier_id,
        "label": tier_labels.get(tier_id) or tier_id,
        "tag": _trim(item.get("tier_class_tag"), 20),
        "source": _first_link(item.get("tier_class_source")),
        "basis": _trim(item.get("tier_class_basis"), MAX_TIER_BASIS),
    }


def _registry_model(
    item: dict[str, Any],
    tier_labels: dict[str, str] | None = None,
    bench_keys: tuple[str, ...] | list[str] = (),
) -> dict[str, Any]:
    benchmarks = []
    for field, label in BENCHMARK_FIELDS:
        value = _number(item.get(field))
        if value is not None:
            benchmarks.append({"field": field, "label": label, "value": value})
    name = _trim(item.get("name"), 120) or ""
    raw_bench = item.get("bench_columns") if isinstance(item.get("bench_columns"), dict) else {}
    bench: dict[str, dict[str, Any]] = {}
    for key in bench_keys:
        entry = _bench_entry(raw_bench.get(key))
        if entry is not None:
            bench[key] = entry
    extras = item.get("extra_benchmarks") if isinstance(item.get("extra_benchmarks"), dict) else {}
    swe = extras.get("swe_bench_pro") if isinstance(extras.get("swe_bench_pro"), dict) else None
    model = {
        "key": str(item.get("key") or name),
        "name": name,
        "provider": _trim(item.get("provider"), 60),
        "group": _trim(item.get("group"), 40),
        "weights": _trim(item.get("weights"), 20),
        "license": _trim(item.get("license"), 120),
        "input_per_1m": _number(item.get("input_per_1m")),
        "output_per_1m": _number(item.get("output_per_1m")),
        "context_window": _number(item.get("context_window")),
        "price_source": (_links(item.get("price_source"), 1) or [None])[0],
        "benchmarks": benchmarks[:6],
        "benchmark_date": _trim(item.get("benchmark_date"), 20),
        "description": _trim(item.get("description"), MAX_DESCRIPTION),
        "best_use": _trim(item.get("best_use"), MAX_DESCRIPTION),
        "tag": _trim(item.get("tag"), 120),
        "sources": _links(item.get("benchmark_sources")),
        "tier_class": _tier_class(item, tier_labels or {}),
        "bench": bench,
        "swe_bench_pro": _bench_entry(swe, _trim(swe.get("who_ran"), MAX_BENCH_NOTE)) if swe else None,
    }
    # One lowercase haystack so the page search is a single substring test.
    model["search"] = " ".join(
        str(part).lower()
        for part in (model["name"], model["key"], model["provider"], model["group"], model["weights"],
                     model["license"], model["description"], model["best_use"],
                     model["tier_class"]["label"] if model["tier_class"] else None)
        if part
    )
    return model


def _most_common(values: Any) -> str | None:
    counts = Counter(value for value in values if value)
    return counts.most_common(1)[0][0] if counts else None


def _compact_bench(models: list[dict[str, Any]], columns: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    """Shrink each bench entry to value and note, plus source, date and tag only when they differ
    from the column source, bench_date and bench_tag. The page falls back to those."""
    column_sources = {column["key"]: column["source"] for column in columns}
    entries = [entry for model in models for entry in model["bench"].values()]
    bench_date = _most_common(entry["date"] for entry in entries)
    bench_tag = _most_common(entry["tag"] for entry in entries)
    for model in models:
        compact_bench: dict[str, dict[str, Any]] = {}
        for key, entry in model["bench"].items():
            compact: dict[str, Any] = {"value": entry["value"]}
            if entry["note"]:
                compact["note"] = entry["note"]
            if entry["source"] and entry["source"] != column_sources.get(key):
                compact["source"] = entry["source"]
            if entry["date"] and entry["date"] != bench_date:
                compact["date"] = entry["date"]
            if entry["tag"] and entry["tag"] != bench_tag:
                compact["tag"] = entry["tag"]
            compact_bench[key] = compact
        model["bench"] = compact_bench
    return bench_date, bench_tag


def _changelog(entries: Any) -> list[dict[str, Any]]:
    found = []
    for entry in (entries if isinstance(entries, list) else [])[-MAX_CHANGELOG:]:
        if not isinstance(entry, dict):
            continue
        raw = entry.get("changes")
        if not isinstance(raw, list):
            raw = [entry.get("notes")] if entry.get("notes") else []
        changes = [text for text in (_trim(item) for item in raw[:MAX_CHANGES]) if text]
        found.append({
            "version": _trim(entry.get("version"), 40),
            "date": _trim(entry.get("date"), 20),
            "time_et": _trim(entry.get("time_et"), 20),
            "changes": changes,
        })
    found.reverse()  # newest first
    return found


def _routing(rows: Any) -> list[dict[str, Any]]:
    found = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        found.append({
            "task_type": _trim(row.get("task_type"), 160),
            "primary_model": _trim(row.get("primary_model"), 240),
            "fallback": _trim(row.get("fallback"), 240),
            "local_option": _trim(row.get("local_option"), 240),
            "why": _trim(row.get("why"), 600),
            "tag": _trim(row.get("tag"), 160),
        })
    return found


def _build(data: dict[str, Any], data_mtime: int) -> dict[str, Any]:
    tier_classes = _tier_classes(data.get("tier_classes"))
    tier_labels = {tier["id"]: tier["label"] for tier in tier_classes}
    benchmark_columns = _benchmark_columns(data.get("benchmark_columns"))
    bench_keys = tuple(column["key"] for column in benchmark_columns)
    models = [
        _registry_model(item, tier_labels, bench_keys)
        for item in data.get("registry") or [] if isinstance(item, dict)
    ]
    for column in benchmark_columns:
        column["coverage"] = sum(1 for model in models if column["key"] in model["bench"])
        column["models"] = len(models)
    bench_scored = sum(1 for model in models if model["bench"])
    bench_date, bench_tag = _compact_bench(models, benchmark_columns)
    categories = _categories(data.get("tasks"))
    routing = _routing(data.get("routing_table"))
    all_changes = data.get("changelog") if isinstance(data.get("changelog"), list) else []

    last_checked = _trim(data.get("last_checked"), 160)
    checked_at = parse_checked(last_checked)

    return {
        "version_label": _trim(data.get("version_label"), 40) or (f"v{data['version']}" if data.get("version") else None),
        "generated_date": _trim(data.get("generated_date"), 20),
        "generated_time_et": _trim(data.get("generated_time_et"), 20),
        "last_checked": last_checked,
        "last_checked_at": checked_at.isoformat() if checked_at else None,
        "last_checked_label": (_trim(_CHECKED_RE.match(last_checked).group(0), 40) + " ET") if checked_at else None,
        "stale_after_hours": STALE_HOURS,
        "file_mtime": data_mtime,
        "example_data": bool(data.get("example_data")),
        "example_note": _trim(data.get("example_note"), MAX_TEXT),
        "ranking_rule": data.get("ranking_rule") if isinstance(data.get("ranking_rule"), dict) else None,
        "categories": categories,
        "routing": routing,
        "models": models,
        "benchmark_columns": benchmark_columns,
        "bench_date": bench_date,
        "bench_tag": bench_tag,
        "tier_classes": tier_classes,
        "changelog": _changelog(all_changes),
        "counts": {
            "models": len(models),
            "categories": len(categories),
            "category_models": sum(len(category["models"]) for category in categories),
            "routing_rows": len(routing),
            "providers": len({model["provider"] for model in models if model["provider"]}),
            "open_weights": sum(1 for model in models if model["weights"] == "open"),
            "changelog_total": len(all_changes),
            "tier_classes": len(tier_classes),
            "bench_scored": bench_scored,
        },
    }


def _stat_key(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def build_payload() -> dict[str, Any]:
    """Compact scoreboard payload. Raises ScoreboardError when data.json is missing or unreadable."""
    path, _ = data_path()
    stat_key = _stat_key(path)
    if stat_key is None:
        raise ScoreboardError("No scoreboard data found.", 404)
    key = (str(path), stat_key)
    with _LOCK:
        if _CACHE["key"] == key and _CACHE["payload"] is not None:
            return _CACHE["payload"]
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ScoreboardError("No scoreboard data found.", 404) from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ScoreboardError("Scoreboard data is unreadable.", 503) from exc
    if not isinstance(data, dict):
        raise ScoreboardError("Scoreboard data is unreadable.", 503)
    payload = _build(data, stat_key[0] // 1_000_000_000)
    with _LOCK:
        _CACHE["key"] = key
        _CACHE["payload"] = payload
    return payload


def _check(path: Path) -> int:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"Cannot read {path}: {exc}")
        return 1
    try:
        data = json.loads(raw)
    except ValueError as exc:
        print(f"Invalid JSON in {path}: {exc}")
        return 1
    if not isinstance(data, dict):
        print(f"{path} does not contain a JSON object.")
        return 1

    tier_classes = _tier_classes(data.get("tier_classes"))
    tier_ids = {tier["id"] for tier in tier_classes}
    tier_labels = {tier["id"]: tier["label"] for tier in tier_classes}
    benchmark_columns = _benchmark_columns(data.get("benchmark_columns"))
    bench_keys = tuple(column["key"] for column in benchmark_columns)
    registry = [item for item in data.get("registry") or [] if isinstance(item, dict)]
    models = [_registry_model(item, tier_labels, bench_keys) for item in registry]
    for column in benchmark_columns:
        column["coverage"] = sum(1 for model in models if column["key"] in model["bench"])
        column["models"] = len(models)

    print(f"Models: {len(models)}")
    for column in benchmark_columns:
        print(f"  {column['label']} ({column['key']}): {column['coverage']}/{column['models']} models")

    used_tiers = sorted({model["tier_class"]["id"] for model in models if model["tier_class"]})
    print(f"Tier classes used: {', '.join(used_tiers) if used_tiers else 'none'}")

    unknown_tiers = sorted({
        str(item.get("tier_class"))
        for item in registry
        if isinstance(item.get("tier_class"), str) and item["tier_class"] and item["tier_class"] not in tier_ids
    })
    for tier_id in unknown_tiers:
        print(f"Warning: unknown tier_class '{tier_id}'")

    for row in data.get("benchmark_columns") or []:
        if not isinstance(row, dict):
            continue
        key = row.get("key")
        source = row.get("source")
        candidates = source if isinstance(source, list) else [source] if source else []
        has_link = any(isinstance(value, str) and re.match(r"^https?://\S+$", value.strip()) for value in candidates)
        if candidates and not has_link:
            print(f"Warning: benchmark column '{key}' source is not an http(s) link")

    checked = parse_checked(data.get("last_checked"))
    if checked is None:
        print("Warning: last_checked is missing or unparseable")
    else:
        age_hours = (datetime.now(db.EASTERN) - checked).total_seconds() / 3600
        if age_hours > STALE_HOURS:
            print(f"Warning: last_checked is {age_hours:.1f} hours old (stale after {STALE_HOURS})")

    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] != "check" or len(args) > 2:
        print("usage: python3 scoreboard.py check [path]")
        return 1
    path = Path(args[1]) if len(args) == 2 else data_path()[0]
    return _check(path)


if __name__ == "__main__":
    raise SystemExit(main())
