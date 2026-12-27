# Get After It

A small daily list, 13-week planner, side-project tracker and read-only model scoreboard for one person. Python serves the pages and stores the list in SQLite. Everything needed for manual use comes with Python 3.10 or newer, including SQLite and access to the system time zone database.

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
- **Up next** adds a new open task (one that is not a must-do, including one bumped out of Daily focus by the cap) to the top of the list, not the bottom. Must-dos and Later tasks keep the old order.
- **Categories** are optional. Add one when you create a task, or open a task's details and choose Category to set or clear it later. Filter Up next by category, including Uncategorized, with the picker beside the list. Switch Up next between By Priority and By Category with the toggle next to the filter; By Category groups tasks under a heading per category. Open Manage categories to rename a category everywhere it is used.
- **Later** parks a task until you bring it back. Open tasks carry forward at midnight in `America/New_York`, including missed days when you restart.
- **Plan** connects goals, weekly targets, and daily time blocks. Check off a linked target to complete its task.
- **Intake** accepts notes from a [local bot](BOT_GUIDE.md). With the default empty model list, review unparsed notes yourself. The chat button copies task context, including notes, to the clipboard. Review it before pasting.
- **Search**, beside Up next, looks across every task in every status. Type a few words and every word must match somewhere in the title, notes, list, or due date. Use the arrow keys and Enter to pick a result; it jumps to the row when one is visible on Today, opening Later first if needed, or opens a detail view when the task is not shown anywhere on the page.
- **Rename** a task by double-clicking its name, or by opening its details and choosing Rename. Enter saves the new name, Escape cancels. A stored tag such as `[Home]` at the start of a title stays in place; only the text after it changes.
- **Subtasks** live inside a task's details as a checklist. Add one by typing into the "+ Add subtask" row and pressing Enter. Check one off, rename it in place, or open its "..." menu to set an owner or due date, move it up or down, delete it, or promote it to its own top-level task. Deleting a subtask shows an Undo toast for a short time before it is gone.
- **Hustle** is a side-project tracker. Each card has a status (Working, Building, Backlog, Archived), a next step, money in and out, and notes. Sort by status, due date, name, or your own order, search as you type, rename a card in place, and archive or restore it. See [the Hustle guide](HUSTLE_GUIDE.md). To try it with fictional example projects, run `python3 hustle.py seed` while the list is empty.

## Model scoreboard

The [Scoreboard](http://127.0.0.1:8787/scoreboard) tab is a read-only page for comparing AI models before you pick one for a job. It never calls a model or sends anything out. It shows:

- **Picks by category** for coding, reasoning and research, with price per job.
- **All models**, a table you can search, filter and sort by any column. Select a model for details and sources.
- **Tier classes** (Flagship, Workhorse, Fast / cheap, Open / local, Free preview) so you can compare like with like.
- **Five benchmark columns**: AA Index (general intelligence), BenchLM Coding, Terminal-Bench (autonomous engineering), BenchLM Agentic, and WebDev Elo (front-end design). A blank cell means no public score was found. Nothing is estimated.
- **Routing table** (which model for which kind of work, with a fallback from a different provider) and a **changelog**.

The page ships with **example data** in [sample_data/scoreboard/data.json](sample_data/scoreboard/data.json): a snapshot of public model facts from public leaderboards, copied on Dec 13, 2026, with a source link on every score and price. Prices and scores change often, so treat it as a starting point and check the links. A banner on the page says when you are looking at the example.

### Use your own data

1. Make a folder named `scoreboard` in your runtime folder (the folder set by `GAIL_HOME`, or this folder when it is not set) and copy the example file in as `data.json`.
2. Edit the copy. Each model under `registry` needs a `name`, `provider`, `tier_class` (one of the ids under `tier_classes`) and, where known, prices per million tokens, `context_window` and a `bench_columns` entry per benchmark with a `value` and a `source` link. Add a model by copying an existing entry. Leave a score out when you cannot find it.
3. Set `last_checked` to today, for example `2026-12-20, 9:00 AM ET`, and remove `example_data` (or set it to false) so the banner goes away. The page warns when `last_checked` is more than 36 hours old.
4. Check the file, then reload the page. No restart is needed.

```sh
python3 scoreboard.py check
```

The check prints the model count, how many models have each benchmark, and any problem it finds. It exits with 1 when the file cannot be read.

To refresh scores on a schedule, ask your assistant to open each benchmark page named under `benchmark_columns`, copy only numbers it can see on the page into `data.json`, run the check, and tell you what changed. Review the diff before you keep it. Keep real keys, account details and private notes out of this file.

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
python3 -m pytest
node --test tests/test_scoreboard_sort.js
node --test tests/test_hustle_sort.js
./smoke.sh
```

`pytest` is optional (`python3 -m pip install pytest`). The sort-helper test needs Node.js and is skipped by the Python tests when Node is missing. The smoke check uses temporary storage. It runs setup twice, verifies exports and recovery, and exercises the HTTP handler. The HTTP tests use a socket pair if the environment denies a loopback listener.
