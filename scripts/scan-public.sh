#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

if ! command -v python3 >/dev/null 2>&1; then
    echo "SCAN FAILED: python3 not available" >&2
    exit 1
fi

PLAYBOOK_BLOCKLIST="${PLAYBOOK_BLOCKLIST:-$HOME/ai-offload/private/ai-ops-playbook-blocklist.txt}"
export PLAYBOOK_BLOCKLIST

exec python3 - <<'PY'
import os
import re
import subprocess
import sys
from pathlib import Path

def fail(message):
    sys.stderr.write("SCAN FAILED: " + message + "\n")
    sys.exit(1)

# --- load the private blocklist (kept outside this repo; never committed here) ---

blocklist_path = Path(os.environ["PLAYBOOK_BLOCKLIST"])

try:
    raw_blocklist = blocklist_path.read_text(encoding="utf-8")
except OSError:
    fail("blocklist missing or empty")

grouped_patterns = {}
for number, raw_line in enumerate(raw_blocklist.splitlines(), 1):
    entry = raw_line.strip()
    if not entry or entry.startswith("#"):
        continue
    category, separator, pattern = entry.partition("\t")
    category = category.strip()
    pattern = pattern.strip()
    if not separator or not category or not pattern:
        fail("blocklist line " + str(number) + " is not category, tab, pattern")
    grouped_patterns.setdefault(category, []).append(pattern)

if not grouped_patterns:
    fail("blocklist missing or empty")

blocklist_checks = {}
for category, patterns in grouped_patterns.items():
    combined = "|".join("(?:" + pattern + ")" for pattern in patterns)
    try:
        blocklist_checks[category] = re.compile(combined, re.I)
    except re.error:
        fail("blocklist contains an invalid regex")

# The public repo slug contains a blocked first name. It is allowed, so strip
# only this exact slug before running the "name" category check.
public_account = re.compile(r"^\s*" + "Ke" + "vinAndSeven" + r"\s*$")
public_slug = re.compile(r"(?<![\w.-])" + "Ke" + r"vinAndSeven(?:/ai-ops-playbook)?(?![\w.-])")

# --- generic checks, independent of the blocklist ---
# Token prefixes are built by concatenation so this file never contains the
# literal prefix text and does not trip its own checks.

_gh_p = "gh" + "p_"
_gh_o = "gh" + "o_"
_gh_pat = "git" + "hub_pat_"
_sk_ant = "sk" + "-" + "ant" + "-"
_sk_proj = "sk" + "-" + "proj" + "-"
_xox_b = "xox" + "b-"
_xox_p = "xox" + "p-"
_akia = "AKI" + "A"
_bgn = "BEG" + "IN"
_pk = "PRIVATE" + " KEY"
_ts_host = "ts" + r"\.net"

secret_pattern = re.compile(
    "|".join(
        [
            re.escape(_sk_ant),
            re.escape(_sk_proj),
            re.escape(_gh_p),
            re.escape(_gh_o),
            re.escape(_gh_pat),
            re.escape(_xox_b),
            re.escape(_xox_p),
            _akia + r"[0-9A-Z]{16}",
            _bgn + r".{0,20}" + _pk,
            r"[Bb]earer\s+[A-Za-z0-9\-_.=]{10,}",
            r"\bpassword\s*[:=]\s*\S{4,}",
        ]
    )
)

tailnet_pattern = re.compile(r"\b[\w-]+\." + _ts_host, re.I)

private_ipv4_pattern = re.compile(
    r"\b("
    r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
    r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
    r"|192\.168\.\d{1,3}\.\d{1,3}"
    r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}"
    r")\b"
)

home_path_pattern = re.compile(r"/(?:Users|home)/[A-Za-z0-9._-]+")

email_pattern = re.compile(
    r"[\w.!#$%&'*+/=?^_`{|}~-]+@([\w-]+(?:\.[\w-]+)+)", re.I
)
allowed_email_domains = {"example.com", "users.noreply.github.com"}

forbidden_filename_pattern = re.compile(
    r"\.env.*|config\.json|.*\.(?:db(?:-.*|\.gz)?|sqlite.*|pem|key)", re.I
)

hits = 0

def report(path_label, line_number, category):
    global hits
    hits += 1
    print(str(path_label) + ":" + str(line_number) + ": " + category, file=sys.stderr)

def scan_text(path_label, line_number, text):
    if "\u2014" in text:
        report(path_label, line_number, "em dash")
    for category, pattern in blocklist_checks.items():
        candidate = text
        if category == "name":
            candidate = public_slug.sub(" ", candidate)
        if pattern.search(candidate):
            report(path_label, line_number, category)
    if secret_pattern.search(text):
        report(path_label, line_number, "secret")
    if tailnet_pattern.search(text):
        report(path_label, line_number, "tailnet")
    if private_ipv4_pattern.search(text):
        report(path_label, line_number, "private-ip")
    if home_path_pattern.search(text):
        report(path_label, line_number, "home-path")
    for match in email_pattern.finditer(text):
        if match.group(1).lower() not in allowed_email_domains:
            report(path_label, line_number, "email")

def walk_error(error):
    report(error.filename, 0, "unreadable directory")

for root, dirs, files in os.walk(".", onerror=walk_error):
    dirs[:] = sorted(name for name in dirs if name != ".git")
    for name in dirs + sorted(files):
        path = Path(root, name)
        scan_text(path, 0, name)
        if name in files:
            if forbidden_filename_pattern.fullmatch(name):
                report(path, 0, "forbidden file")
            if path.is_symlink():
                report(path, 0, "unreviewed symlink")
            elif not path.is_file():
                report(path, 0, "special file")
            else:
                try:
                    with path.open(encoding="utf-8", errors="replace") as source:
                        for number, line in enumerate(source, 1):
                            scan_text(path, number, line)
                except OSError:
                    report(path, 0, "unreadable file")

# --- git history: every commit reachable from any ref, and every blob ---

if Path(".git").exists():
    def run_git(args):
        return subprocess.run(
            ["git"] + args, capture_output=True, text=False, check=True
        ).stdout

    record_sep = "\x1e"
    field_sep = "\x1f"
    log_format = (
        "%H" + field_sep + "%ae" + field_sep + "%ce" + field_sep
        + "%an" + field_sep + "%cn" + field_sep + "%B" + record_sep
    )
    log_output = run_git(["log", "--all", "--format=" + log_format]).decode(
        "utf-8", errors="replace"
    )
    for record in log_output.split(record_sep):
        record = record.strip("\n")
        if not record:
            continue
        fields = record.split(field_sep, 5)
        if len(fields) < 6:
            continue
        sha, author_email, committer_email, author_name, committer_name, message = fields
        label = "git:" + sha[:12]
        for email in (author_email, committer_email):
            if not email.lower().endswith("@users.noreply.github.com"):
                report(label, 0, "git-email")
        for name in (author_name, committer_name):
            # The public account handle is allowed as a commit identity.
            scan_text(label, 0, public_account.sub(" ", name))
        for number, line in enumerate(message.splitlines(), 1):
            scan_text(label, number, line)

    objects_output = run_git(["rev-list", "--all", "--objects"]).decode(
        "utf-8", errors="replace"
    )
    seen_blobs = set()
    for entry in objects_output.splitlines():
        if not entry:
            continue
        parts = entry.split(" ", 1)
        object_sha = parts[0]
        object_path = parts[1] if len(parts) > 1 else ""
        if object_sha in seen_blobs:
            continue
        object_type = run_git(["cat-file", "-t", object_sha]).decode().strip()
        if object_type != "blob":
            continue
        seen_blobs.add(object_sha)
        blob_bytes = run_git(["cat-file", "-p", object_sha])
        blob_text = blob_bytes.decode("utf-8", errors="replace")
        label = "git-blob:" + object_sha[:12] + (" (" + object_path + ")" if object_path else "")
        scan_text(label, 0, object_path)
        for number, line in enumerate(blob_text.splitlines(), 1):
            scan_text(label, number, line)
else:
    print("git history check skipped: .git not found", file=sys.stderr)

if hits:
    fail(str(hits) + " matches")
print("SCAN CLEAN: 0 matches")
PY
