"""Local inbox watcher and model extraction chain."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import db


SYSTEM_PROMPT = (
    "Turn walk-call notes into tasks. Output JSON exactly as "
    '{"tasks":[{"title":"verb-first max 80 chars","due_date":"YYYY-MM-DD or null",'
    '"must_do":false,"notes":"short or null"}]}. '
    "Resolve dates against the America/New_York date supplied by the user. "
    "Extract only real action items. Do not invent tasks."
)


class ConfigError(ValueError):
    pass


class ModelError(RuntimeError):
    pass


class ModelOutputError(ModelError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        return None


def _safe_log(home: Path, filename: str, message: str) -> None:
    path = home / "logs" / filename
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"{db.utc_timestamp()} {message}\n")
    os.chmod(path, 0o600)


def validate_config(config: Any) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise ConfigError("config must be a JSON object")
    models = config.get("models")
    if not isinstance(models, list):
        raise ConfigError("models must be a list")
    checked_models: list[dict[str, Any]] = []
    for item in models:
        if not isinstance(item, dict):
            raise ConfigError("each model must be an object")
        provider = item.get("provider")
        if provider not in {"ollama", "anthropic"}:
            raise ConfigError("provider is not allowed")
        model = item.get("model")
        timeout = item.get("timeout_s", 180)
        if not isinstance(model, str) or not model or len(model) > 200:
            raise ConfigError("model name is invalid")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 1 <= timeout <= 600:
            raise ConfigError("timeout_s must be from 1 to 600")
        checked = dict(item)
        checked["timeout_s"] = float(timeout)
        if provider == "ollama":
            url = item.get("url")
            if not isinstance(url, str):
                raise ConfigError("Ollama URL is required")
            parsed = urllib.parse.urlparse(url)
            if (
                parsed.scheme != "http"
                or parsed.hostname not in {"127.0.0.1", "localhost"}
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path != "/api/chat"
                or parsed.params
                or parsed.query
                or parsed.fragment
            ):
                raise ConfigError("Ollama URL must be a local http /api/chat URL")
            try:
                port = parsed.port
            except ValueError as exc:
                raise ConfigError("Ollama URL port is invalid") from exc
            if port is not None and not 1 <= port <= 65535:
                raise ConfigError("Ollama URL port is invalid")
        else:
            url = item.get("url", "https://api.anthropic.com/v1/messages")
            if url != "https://api.anthropic.com/v1/messages":
                raise ConfigError("Anthropic URL is fixed")
            checked["url"] = url
        checked_models.append(checked)
    enabled = config.get("anthropic_enabled", False)
    if type(enabled) is not bool:
        raise ConfigError("anthropic_enabled must be true or false")
    cap = config.get("must_do_cap", 3)
    port = config.get("port", 8787)
    if isinstance(cap, bool) or not isinstance(cap, int) or not 1 <= cap <= 99:
        raise ConfigError("must_do_cap must be an integer from 1 to 99")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ConfigError("port must be an integer from 1 to 65535")
    destinations = config.get("backup_destinations", [])
    if not isinstance(destinations, list) or any(not isinstance(item, str) for item in destinations):
        raise ConfigError("backup_destinations must be a list of paths")
    if any(not Path(item).is_absolute() for item in destinations):
        raise ConfigError("backup destinations must be absolute paths")
    result = dict(config)
    result["models"] = checked_models
    result["anthropic_enabled"] = enabled
    result["must_do_cap"] = cap
    result["port"] = port
    result["backup_destinations"] = destinations
    return result


def load_config(home: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    root = db.ensure_runtime(home)
    path = root / "config.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError("config.json is not valid JSON") from exc
    return validate_config(raw)


def validate_task_output(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or set(payload) != {"tasks"}:
        raise ModelOutputError("model output must contain only tasks")
    tasks = payload["tasks"]
    if not isinstance(tasks, list) or len(tasks) > 100:
        raise ModelOutputError("tasks must be a list with at most 100 items")
    validated: list[dict[str, Any]] = []
    expected = {"title", "due_date", "must_do", "notes"}
    for item in tasks:
        if not isinstance(item, dict) or set(item) != expected:
            raise ModelOutputError("each task must use the required fields")
        title = item["title"]
        due_date = item["due_date"]
        must_do = item["must_do"]
        notes = item["notes"]
        if not isinstance(title, str) or title != title.strip() or "\n" in title or not 1 <= len(title) <= 80:
            raise ModelOutputError("task title is invalid")
        if due_date is not None:
            if not isinstance(due_date, str):
                raise ModelOutputError("due_date is invalid")
            try:
                parsed_due = date.fromisoformat(due_date)
            except ValueError as exc:
                raise ModelOutputError("due_date is invalid") from exc
            if parsed_due.isoformat() != due_date:
                raise ModelOutputError("due_date is invalid")
        if type(must_do) is not bool:
            raise ModelOutputError("must_do is invalid")
        if notes is not None and (not isinstance(notes, str) or len(notes) > 500):
            raise ModelOutputError("notes is invalid")
        validated.append(
            {"title": title, "due_date": due_date, "must_do": must_do, "notes": notes}
        )
    return validated


def _decode_model_json(text: Any) -> list[dict[str, Any]]:
    if not isinstance(text, str):
        raise ModelOutputError("model response did not contain text")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ModelOutputError("model response was not JSON") from exc
    return validate_task_output(payload)


class ModelChain:
    def __init__(
        self,
        config: dict[str, Any],
        opener: Callable[..., Any] | None = None,
    ) -> None:
        self.config = validate_config(config)
        self.opener = opener

    def extract(self, raw_text: str, today: str) -> tuple[list[dict[str, Any]], str]:
        last_error: Exception | None = None
        attempted = False
        for model in self.config["models"]:
            provider = model["provider"]
            if provider == "anthropic" and not self.config["anthropic_enabled"]:
                continue
            attempted = True
            for attempt in range(2):
                try:
                    if provider == "ollama":
                        tasks = self._ollama(model, raw_text, today)
                    else:
                        tasks = self._anthropic(model, raw_text, today)
                    return tasks, str(model["model"])
                except ModelOutputError as exc:
                    last_error = exc
                    if attempt == 0:
                        continue
                    break
                except (ModelError, OSError, urllib.error.URLError, urllib.error.HTTPError) as exc:
                    last_error = exc
                    break
        if not attempted:
            raise ModelError("no enabled model is configured")
        raise ModelError("model chain failed") from last_error

    def _prompt(self, raw_text: str, today: str) -> str:
        current_date = date.fromisoformat(today)
        date_lookup = "\n".join(
            (current_date + timedelta(days=offset)).strftime("%A %Y-%m-%d")
            for offset in range(14)
        )
        return (
            f"Today in America/New_York is {current_date.strftime('%A %Y-%m-%d')}.\n\n"
            "For weekday and relative date references, copy the date exactly from the "
            "lookup table below. Use the first matching row after today for references "
            "such as \"Tuesday\" and \"next Monday\". For \"tomorrow\", use the row "
            "immediately after today. Treat \"end of week\" as the coming Friday, "
            "including today when today is Friday.\n\n"
            "Date lookup table for the next 14 days, including today "
            "(America/New_York):\n"
            f"{date_lookup}\n\n"
            f"Walk-call notes:\n{raw_text}"
        )

    def _request(self, request: urllib.request.Request, timeout: float) -> Any:
        if self.opener is not None:
            open_request = self.opener
        elif urllib.parse.urlparse(request.full_url).hostname in {"127.0.0.1", "localhost"}:
            open_request = urllib.request.build_opener(
                urllib.request.ProxyHandler({}), _NoRedirect()
            ).open
        else:
            open_request = urllib.request.urlopen
        with open_request(request, timeout=timeout) as response:
            body = response.read()
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ModelOutputError("model endpoint returned invalid JSON") from exc

    def _ollama(self, model: dict[str, Any], raw_text: str, today: str) -> list[dict[str, Any]]:
        payload = {
            "model": model["model"],
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": self._prompt(raw_text, today)},
            ],
            "stream": False,
            "options": {"temperature": 0},
            "format": "json",
            "think": False,
        }
        request = urllib.request.Request(
            model["url"],
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        result = self._request(request, model["timeout_s"])
        try:
            content = result["message"]["content"]
        except (TypeError, KeyError) as exc:
            raise ModelOutputError("Ollama response shape is invalid") from exc
        return _decode_model_json(content)

    def _anthropic(self, model: dict[str, Any], raw_text: str, today: str) -> list[dict[str, Any]]:
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise ModelError("Anthropic is enabled but its key is unavailable")
        payload = {
            "model": model["model"],
            "max_tokens": 2048,
            "temperature": 0,
            "system": SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": self._prompt(raw_text, today)}],
        }
        request = urllib.request.Request(
            model["url"],
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
            },
            method="POST",
        )
        result = self._request(request, model["timeout_s"])
        try:
            content = result["content"][0]["text"]
        except (TypeError, KeyError, IndexError) as exc:
            raise ModelOutputError("Anthropic response shape is invalid") from exc
        return _decode_model_json(content)


def _move_without_overwrite(source: Path, destination_dir: Path) -> Path:
    target = destination_dir / source.name
    number = 1
    while target.exists():
        target = destination_dir / f"{source.stem}-{number}{source.suffix}"
        number += 1
    os.replace(source, target)
    return target


def process_file(
    path: Path,
    home: str | os.PathLike[str] | None = None,
    config: dict[str, Any] | None = None,
    model_runner: Callable[[str, str, dict[str, Any]], tuple[list[dict[str, Any]], str]] | None = None,
    now: datetime | None = None,
) -> bool:
    root = db.ensure_runtime(home)
    config_value = validate_config(config) if config is not None else load_config(root)
    database = db.initialize(root, config_value["must_do_cap"])
    current = now or db.utc_now()
    received = db.utc_timestamp(current)
    raw_text = path.read_text(encoding="utf-8", errors="replace")
    conn = db.connect(database)
    intake_id = 0
    started = time.monotonic()
    try:
        prior = conn.execute(
            "SELECT id, status, raw_text FROM intake WHERE filename = ? ORDER BY id DESC LIMIT 1",
            (path.name,),
        ).fetchone()
        if prior is not None and prior["raw_text"] == raw_text:
            if prior["status"] == "parsed":
                _move_without_overwrite(path, root / "inbox" / "processed")
                return True
            if prior["status"] == "unparsed":
                _move_without_overwrite(path, root / "inbox" / "failed")
                return False
        cursor = conn.execute(
            "INSERT INTO intake(received_at, filename, raw_text, status) "
            "VALUES (?, ?, ?, 'unparsed')",
            (received, path.name, raw_text),
        )
        intake_id = int(cursor.lastrowid)
        conn.commit()
        parsed_committed = False
        try:
            if model_runner is None:
                tasks, model_used = ModelChain(config_value).extract(raw_text, db.today_string(current))
            else:
                tasks, model_used = model_runner(raw_text, db.today_string(current), config_value)
            tasks = validate_task_output({"tasks": tasks})
            if not isinstance(model_used, str) or not model_used:
                raise ModelError("model name is invalid")
            created = 0
            wanted = 0
            try:
                for item in tasks:
                    _task, conflict = db.create_task(
                        conn,
                        item["title"],
                        notes=item["notes"],
                        due_date=item["due_date"],
                        must_do=item["must_do"],
                        source="walk-call",
                        intake_id=intake_id,
                        now=current,
                        commit=False,
                    )
                    created += 1
                    wanted += int(conflict)
                conn.execute(
                    "UPDATE intake SET status = 'parsed', model_used = ?, parsed_json = ?, error = NULL "
                    "WHERE id = ?",
                    (
                        model_used,
                        json.dumps({"tasks": tasks}, separators=(",", ":"), sort_keys=True),
                        intake_id,
                    ),
                )
                conn.commit()
                parsed_committed = True
            except Exception:
                conn.rollback()
                raise
            move_failed = False
            try:
                _move_without_overwrite(path, root / "inbox" / "processed")
            except OSError:
                move_failed = True
            duration_ms = int((time.monotonic() - started) * 1000)
            _safe_log(
                root,
                "intake.log",
                f"intake_id={intake_id} status=parsed count={created} wanted={wanted} "
                f"model={model_used} move_failed={int(move_failed)} duration_ms={duration_ms}",
            )
            return True
        except Exception:
            if parsed_committed:
                return True
            conn.rollback()
            conn.execute(
                "UPDATE intake SET status = 'unparsed', error = 'model chain failed' WHERE id = ?",
                (intake_id,),
            )
            conn.commit()
            move_failed = False
            try:
                _move_without_overwrite(path, root / "inbox" / "failed")
            except OSError:
                move_failed = True
            duration_ms = int((time.monotonic() - started) * 1000)
            _safe_log(
                root,
                "intake.log",
                f"intake_id={intake_id} status=unparsed count=0 "
                f"move_failed={int(move_failed)} duration_ms={duration_ms}",
            )
            return False
    finally:
        conn.close()


def scan_once(
    home: str | os.PathLike[str] | None = None,
    config: dict[str, Any] | None = None,
    model_runner: Callable[[str, str, dict[str, Any]], tuple[list[dict[str, Any]], str]] | None = None,
    min_age_seconds: float = 5.0,
    now: datetime | None = None,
) -> dict[str, int]:
    root = db.ensure_runtime(home)
    config_value = validate_config(config) if config is not None else load_config(root)
    inbox = root / "inbox"
    counts = {"seen": 0, "parsed": 0, "unparsed": 0}
    real_now = time.time()
    for path in sorted(inbox.iterdir(), key=lambda item: item.name):
        if path.name.startswith(".") or path.name.endswith(".tmp"):
            continue
        if path.suffix.lower() not in {".md", ".txt"} or path.is_symlink() or not path.is_file():
            continue
        try:
            if real_now - path.stat().st_mtime < min_age_seconds:
                continue
        except OSError:
            continue
        counts["seen"] += 1
        if process_file(path, root, config_value, model_runner, now):
            counts["parsed"] += 1
        else:
            counts["unparsed"] += 1
    return counts


def write_intake_file(
    text: str,
    source: str = "local",
    home: str | os.PathLike[str] | None = None,
    now: datetime | None = None,
) -> str:
    if not isinstance(text, str) or not text.strip():
        raise db.ValidationError("text is required")
    if len(text.encode("utf-8")) > 1_000_000:
        raise db.ValidationError("text is too large")
    if not isinstance(source, str):
        raise db.ValidationError("source must be text")
    safe_source = re.sub(r"[^a-zA-Z0-9]+", "-", source).strip("-").lower()[:30] or "local"
    root = db.ensure_runtime(home)
    local = db.eastern_now(now or db.utc_now())
    base = local.strftime("%Y-%m-%d-%H%M%S-%f") + f"-{safe_source}"
    inbox = root / "inbox"
    final = inbox / f"{base}.md"
    number = 1
    while final.exists() or final.with_suffix(".tmp").exists():
        final = inbox / f"{base}-{number}.md"
        number += 1
    temporary = final.with_suffix(".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, final)
    except Exception:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        raise
    return final.name


class InboxWatcher(threading.Thread):
    def __init__(
        self,
        home: Path,
        config: dict[str, Any],
        stop_event: threading.Event,
        on_change: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(name="gail-inbox", daemon=True)
        self.home = home
        self.config = config
        self.stop_event = stop_event
        self.on_change = on_change

    def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                counts = scan_once(self.home, self.config)
                if counts["seen"] and self.on_change is not None:
                    self.on_change()
            except Exception:
                _safe_log(self.home, "intake.log", "watcher scan failed")
            self.stop_event.wait(30)


def main() -> int:
    config = load_config()
    counts = scan_once(config=config)
    print(f"Inbox scan complete: parsed={counts['parsed']} unparsed={counts['unparsed']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
