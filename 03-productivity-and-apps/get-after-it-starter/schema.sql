PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    notes TEXT,
    plan_date TEXT NOT NULL,
    due_date TEXT,
    must_do INTEGER NOT NULL DEFAULT 0 CHECK (must_do IN (0, 1)),
    wanted_must_do INTEGER NOT NULL DEFAULT 0 CHECK (wanted_must_do IN (0, 1)),
    position INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'dropped', 'later')),
    created_at TEXT NOT NULL,
    closed_at TEXT,
    rollover_count INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'manual',
    intake_id INTEGER,
    sort_order INTEGER NOT NULL DEFAULT 0,
    list_group TEXT
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN (
        'created', 'rolled', 'completed', 'reopened', 'dropped',
        'moved_later', 'must_do_set', 'must_do_unset'
    )),
    detail TEXT,
    FOREIGN KEY (task_id) REFERENCES tasks(id)
);

CREATE TABLE IF NOT EXISTS intake (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at TEXT NOT NULL,
    filename TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('parsed', 'unparsed', 'failed')),
    model_used TEXT,
    parsed_json TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS undo_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    before_json TEXT NOT NULL,
    after_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    used_at TEXT,
    FOREIGN KEY (task_id) REFERENCES tasks(id)
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tasks_today ON tasks(plan_date, status, must_do, position);
CREATE INDEX IF NOT EXISTS idx_tasks_closed ON tasks(closed_at, status);
CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id, ts);
CREATE INDEX IF NOT EXISTS idx_events_kind_ts ON events(kind, ts);
CREATE INDEX IF NOT EXISTS idx_intake_status ON intake(status, received_at);

-- Subtasks: checklist items inside a task. Additive only, no change to the tasks table.
-- Delete is soft (deleted_at set); restore clears it. promoted_task_id links to the new
-- top-level task created by the promote action.
CREATE TABLE IF NOT EXISTS subtasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES tasks(id),
    title TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
    owner TEXT,
    due_date TEXT,
    notes TEXT,
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    deleted_at TEXT,
    promoted_task_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_subtasks_task_position ON subtasks(task_id, position);

INSERT OR IGNORE INTO meta(key, value) VALUES ('must_do_cap', '3');

CREATE TRIGGER IF NOT EXISTS events_no_update
BEFORE UPDATE ON events
BEGIN
    SELECT RAISE(ABORT, 'events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS events_no_delete
BEFORE DELETE ON events
BEGIN
    SELECT RAISE(ABORT, 'events are append-only');
END;
