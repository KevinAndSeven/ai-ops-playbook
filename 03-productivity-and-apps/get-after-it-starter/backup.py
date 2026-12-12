"""Manual SQLite backup and restore verification."""

from __future__ import annotations

import gzip
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

import db
from intake import load_config


BACKUP_PATTERN = re.compile(r"^tasks-(\d{8})-\d{4}\.(db|json)\.gz$")

class RestoreTestError(RuntimeError):
    pass


def _append_log(root: Path, filename: str, message: str) -> None:
    path = root / "logs" / filename
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"{db.utc_timestamp()} {message}\n")
    os.chmod(path, 0o600)


def _gzip_file(source: Path, target: Path) -> None:
    temporary = target.with_name(target.name + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with source.open("rb") as input_handle, os.fdopen(descriptor, "wb") as raw_output:
            with gzip.GzipFile(fileobj=raw_output, mode="wb", mtime=0) as output_handle:
                shutil.copyfileobj(input_handle, output_handle)
            raw_output.flush()
            os.fsync(raw_output.fileno())
        os.replace(temporary, target)
        os.chmod(target, 0o600)
    except Exception:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        raise


def _gzip_json(target: Path, payload: dict[str, Any]) -> None:
    temporary = target.with_name(target.name + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as raw_output:
            with gzip.GzipFile(fileobj=raw_output, mode="wb", mtime=0) as output_handle:
                output_handle.write((json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8"))
            raw_output.flush()
            os.fsync(raw_output.fileno())
        os.replace(temporary, target)
        os.chmod(target, 0o600)
    except Exception:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        raise


def run_backup(
    home: str | os.PathLike[str] | None = None,
    now: datetime | None = None,
) -> tuple[Path, Path]:
    root = db.ensure_runtime(home)
    config = load_config(root)
    database = db.initialize(root, config["must_do_cap"])
    current = now or db.utc_now()
    stamp = db.eastern_now(current).strftime("%Y%m%d-%H%M")
    backup_dir = root / "backups"
    plain_database = backup_dir / f"tasks-{stamp}.db"
    database_gzip = backup_dir / f"tasks-{stamp}.db.gz"
    json_gzip = backup_dir / f"tasks-{stamp}.json.gz"

    source = db.connect(database)
    try:
        destination = sqlite3.connect(str(plain_database))
        try:
            source.backup(destination)
        finally:
            destination.close()
        os.chmod(plain_database, 0o600)
        rows = [dict(row) for row in source.execute("SELECT * FROM tasks ORDER BY id").fetchall()]
    finally:
        source.close()
    try:
        _gzip_file(plain_database, database_gzip)
    finally:
        try:
            plain_database.unlink()
        except FileNotFoundError:
            pass
    _gzip_json(
        json_gzip,
        {"exported_at": db.utc_timestamp(current), "task_count": len(rows), "tasks": rows},
    )
    copied = 0
    destinations = list(config["backup_destinations"])
    for destination_index, destination_text in enumerate(destinations, start=1):
        destination_path = Path(destination_text)
        if not destination_path.exists() or not destination_path.is_dir():
            _append_log(root, "backup.log", f"destination missing index={destination_index}")
            continue
        try:
            shutil.copy2(database_gzip, destination_path / database_gzip.name)
            shutil.copy2(json_gzip, destination_path / json_gzip.name)
            copied += 1
        except OSError:
            _append_log(root, "backup.log", f"destination copy failed index={destination_index}")
    _append_log(
        root,
        "backup.log",
        f"backup complete task_count={len(rows)} copied_destinations={copied}"
    )
    return database_gzip, json_gzip


def _live_signature(database: Path) -> tuple[int, int | None]:
    conn = db.connect(database)
    try:
        row = conn.execute("SELECT COUNT(*) AS count, MAX(id) AS max_id FROM tasks").fetchone()
        return int(row["count"]), int(row["max_id"]) if row["max_id"] is not None else None
    finally:
        conn.close()


def restore_test(home: str | os.PathLike[str] | None = None) -> bool:
    root = db.ensure_runtime(home)
    config = load_config(root)
    live_database = db.initialize(root, config["must_do_cap"])
    candidates = sorted(
        path
        for path in (root / "backups").iterdir()
        if path.name.endswith(".db.gz") and BACKUP_PATTERN.match(path.name) and path.is_file()
    )
    if not candidates:
        _append_log(root, "restore-test.log", "result=failed reason=no-backup")
        raise RestoreTestError("no local database backup found")
    newest = candidates[-1]
    descriptor, temporary_name = tempfile.mkstemp(
        prefix="restore-test-", suffix=".db", dir=root / "backups"
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        with gzip.open(newest, "rb") as source, temporary.open("wb") as destination:
            shutil.copyfileobj(source, destination)
        restored = sqlite3.connect(str(temporary))
        try:
            integrity = restored.execute("PRAGMA integrity_check").fetchone()[0]
            row = restored.execute("SELECT COUNT(*) AS count, MAX(id) AS max_id FROM tasks").fetchone()
            backup_signature = (int(row[0]), int(row[1]) if row[1] is not None else None)
        finally:
            restored.close()
        live_signature = _live_signature(live_database)
        if integrity != "ok":
            raise RestoreTestError("integrity check failed")
        if backup_signature != live_signature:
            raise RestoreTestError("backup does not match live task signature")
        _append_log(
            root,
            "restore-test.log",
            f"result=ok task_count={live_signature[0]} max_id={live_signature[1]}",
        )
        return True
    except Exception as exc:
        _append_log(root, "restore-test.log", f"result=failed reason={type(exc).__name__}")
        if isinstance(exc, RestoreTestError):
            raise
        raise RestoreTestError("restore test failed") from exc
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments == ["run"]:
        database_backup, json_backup = run_backup()
        print(f"Backup complete: {database_backup.name}, {json_backup.name}")
        return 0
    if arguments == ["restore-test"]:
        try:
            restore_test()
        except RestoreTestError as exc:
            print(f"Restore test failed: {exc}", file=sys.stderr)
            return 1
        print("Restore test passed")
        return 0
    print("Usage: python3 backup.py run | python3 backup.py restore-test", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
