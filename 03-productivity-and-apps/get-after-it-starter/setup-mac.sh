#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
if ! command -v python3 >/dev/null || ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    echo "Install Python 3.10 or newer, then run setup again." >&2
    exit 1
fi
python3 -B - <<'PY'
import plistlib
import sys

import app
import db
import intake
import planner

# First run copies the example with a random token. Later runs preserve it.
home = db.ensure_runtime()
config = intake.load_config(home)
if not config.get("local_token"):
    sys.exit("Local token missing. Move the old config.json to a private location and rerun setup.")
app._verify_host(config)
database = db.initialize(home, config["must_do_cap"])
(home / "planner.enabled").touch()
conn = db.connect(database)
try:
    planner.ensure_schema(conn)
finally:
    conn.close()
print("Ready. From this folder, run python3 app.py")
print(f"Open http://127.0.0.1:{app._port_from_config(config)}/  (Ctrl+C stops the server)")
print("Optional login agent template for ~/Library/LaunchAgents/local.getafterit.plist")
print("Nothing has been installed. Keep this machine-specific template private.")
print(plistlib.dumps({
    "Label": "local.getafterit",
    "ProgramArguments": [sys.executable, str(db.APP_ROOT / "app.py")],
    "WorkingDirectory": str(db.APP_ROOT),
    "EnvironmentVariables": {"GAIL_HOME": str(home), "GAIL_PORT": str(app._port_from_config(config))},
    "RunAtLoad": True,
}).decode())
PY
