#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
exec python3 - <<'PY'
import os
import re
import sys
from pathlib import Path

rules = {
    "credential": r"sk-ant-|sk-proj-|ghp_|gho_|github_pat_|xoxb-|xoxp-|AKIA[0-9A-Z]{16}|BEGIN.*PRIVATE KEY",
    "machine": r"ts\.net|tail0455ef|seven-ai|/Users/[a-zA-Z0-9._-]+|100\.64\.|100\.1[0-9]{2}\.",
    "phone": r"\b[0-9]{3}[-.) ]+[0-9]{3}[-. ]+[0-9]{4}\b",
    "location": r"ocala|brookfield|1311\s+se|34471|dade\s+city",
    "name": r"valerie|kristen|emily|reed|deau|choate|callahan|laferriere|attila|mandel|gulick|kevin|frank",
    "business": r"idlex|extreme\s+hd|extmfg|shc\s+9924|lp\s+alpha|eapu|form31|thingsboard|fastfence|scs-aviation|zephyr",
}
public_slug = re.compile(r"(?<![\w.-])KevinAndSeven/ai-ops-playbook(?![\w.-])")
checks = {key: re.compile(pattern, re.I) for key, pattern in rules.items()}
email = re.compile(r"[\w.!#$%&'*+/=?^_`{|}~-]+@([\w-]+(?:\.[\w-]+)+)", re.I)
forbidden = re.compile(r"\.env.*|config\.json|.*\.(?:db(?:-.*|\.gz)?|sqlite.*|pem|key)", re.I)
hits = 0

def report(path, line, kind):
    global hits
    hits += 1
    print(f"{path}:{line}: {kind}", file=sys.stderr)

def inspect(path, number, line):
    if "\u2014" in line:
        report(path, number, "em dash")
    # The scanner contains literal denylist examples. Still check its punctuation.
    if path == Path("scripts/scan-public.sh"):
        return
    for kind, pattern in checks.items():
        candidate = line
        if kind == "name" and number and path.suffix.lower() == ".md":
            candidate = public_slug.sub(" ", line)
        if pattern.search(candidate):
            report(path, number, kind)
    for address in email.finditer(line):
        if address[1].lower() not in {"example.com", "users.noreply.github.com"}:
            report(path, number, "email")

def walk_error(error):
    report(error.filename, 0, "unreadable directory")

for root, dirs, files in os.walk(".", onerror=walk_error):
    dirs[:] = sorted(name for name in dirs if name != ".git")
    for name in dirs + sorted(files):
        path = Path(root, name)
        inspect(path, 0, name)
        if forbidden.fullmatch(name):
            report(path, 0, "forbidden file")
        if path.is_symlink():
            report(path, 0, "unreviewed symlink")
        elif name in files:
            if not path.is_file():
                report(path, 0, "special file")
                continue
            try:
                with path.open(encoding="utf-8", errors="replace") as source:
                    for number, line in enumerate(source, 1):
                        inspect(path, number, line)
            except OSError:
                report(path, 0, "unreadable file")
if hits:
    sys.exit(f"SCAN FAILED: {hits} matches")
print("SCAN CLEAN: 0 matches")
PY
