#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
python3 - <<'PY'
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory(dir=".") as folder:
    home = Path(folder).resolve()
    env = dict(os.environ, GAIL_HOME=str(home))
    def run(*args):
        return subprocess.check_output(args, env=env, text=True)

    def setup():
        output = run("./setup-mac.sh")
        template = plistlib.loads(output[output.index("<?xml"):].encode())
        assert template["Label"] == "local.getafterit"
        return json.loads((home / "config.json").read_text())["local_token"]

    token = setup()
    assert len(token) >= 32 and setup() == token
    assert (home / "planner.enabled").exists()
    assert (home / "data" / "tasks.db").exists()
    run(sys.executable, "app.py", "--once")
    assert (home / "exports" / "today-summary.json").exists()
    run(sys.executable, "backup.py", "restore-test")
    print("Setup, maintenance, export and restore passed.")
PY
python3 -m unittest tests.test_planner.HttpTests
