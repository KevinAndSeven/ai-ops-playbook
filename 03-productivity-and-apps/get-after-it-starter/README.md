# Get After It

A small daily list and 13-week planner for one person. Python serves the pages and stores the list in SQLite. Everything needed for manual use comes with Python 3.10 or newer, including SQLite and access to the system time zone database.

## First run

Use a private working copy of this folder. In Terminal, from that copy, run

```sh
./setup-mac.sh
python3 app.py
```

Open [Today](http://127.0.0.1:8787/) and add a task. Mark it as a must-do, then open [Plan](http://127.0.0.1:8787/plan) to set a quarter and link a daily target. Refresh to confirm it saved. Stop the server with Ctrl+C. After a restart, reload any old browser tabs.

Setup creates a private `config.json` from [the example](config.example.json), generates a random local token, initializes SQLite, and enables Plan. Rerunning setup preserves your settings. The optional login agent template printed by setup contains machine-specific paths. To start at login on macOS, save only the XML in the printed location and log in again. Run just one server at a time.

On Linux you can use the same shell script and ignore the login agent. If you need separate storage, set `GAIL_HOME` to a private absolute directory before setup and keep that setting for every command.

## Daily use

- **Today** holds three open must-dos by default. Additional work stays visible under other tasks. Close one to free a slot. Change `must_do_cap` in your private settings and restart to adjust it.
- **Later** parks a task until you bring it back. Open tasks carry forward at midnight in `America/New_York`, including missed days when you restart.
- **Plan** connects goals, weekly targets, and daily time blocks. Check off a linked target to complete its task.
- **Intake** accepts notes from a [local bot](BOT_GUIDE.md). With the default empty model list, review unparsed notes yourself. The chat button copies task context, including notes, to the clipboard. Review it before pasting.

## Storage and recovery

Keep the app on a trusted, single-user machine. Anyone who can load the local page can use the list. Never forward the port. The database, inbox, exports, logs, settings, and backups can contain private information. Git ignores these files, but they still travel with a folder copy.

The app saves compressed SQLite and task JSON snapshots in `backups/` at startup and once per new day while running. Runs within a minute share a filename. Copies stay on disk until you remove them. Keep a separate private copy on another disk for recovery from disk failure.

```sh
python3 export.py
python3 backup.py run
python3 backup.py restore-test
```

The export writes daily Markdown and JSON under `exports/`. The restore test decompresses the newest database into a temporary file, checks SQLite integrity, and compares task count and highest ID with the live list. Run it just after backup, before changing tasks. It does not compare every field.

To recover, stop the server, preserve the current runtime folder, then decompress the chosen database snapshot into `data/tasks.db` in a fresh private runtime folder. Point `GAIL_HOME` there, rerun setup, start the app, and verify the list and planner before retiring the old copy.

## Checks

```sh
python3 -m py_compile *.py
python3 -m unittest discover
./smoke.sh
```

The smoke check uses temporary storage. It runs setup twice, verifies exports and recovery, and exercises the HTTP handler. The HTTP tests use a socket pair if the environment denies a loopback listener.
