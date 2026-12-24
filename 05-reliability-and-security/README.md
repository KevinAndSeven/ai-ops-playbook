# Reliability and security

## Practice an outage before it matters

Use synthetic records in a disposable workspace. Pick an owner, record the last verified result, and time the recovery.

| Drill | Fallback | Passing check |
| --- | --- | --- |
| Make the preferred model unavailable | Resume the saved brief on an approved alternate or queue it | Same privacy limits, budget, and acceptance test |
| Pause a calendar feed | Show the last successful refresh and ask for manual confirmation | The brief flags the gap and clears it after refresh |
| Simulate a lost task list | Run the starter's [restore test](../03-productivity-and-apps/get-after-it-starter/README.md#storage-and-recovery) against a sample backup | SQLite integrity, count, and highest ID match |

Before restarting a worker, check whether its previous attempt already wrote the result. Reconcile by job ID, then resume only unfinished work. Record the recovery time, missing data, and one change to try in the next drill.

## Separate private work from public examples

Keep live settings, personal notes, databases, exports, inboxes, logs, and backups in private storage. Keep credentials out of both repositories. Copy only reviewed source, synthetic examples, and scrubbed notes into the public tree. Never carry over private Git history.

Review the [root ignore rules](../.gitignore) and [starter rules](../03-productivity-and-apps/get-after-it-starter/.gitignore) whenever a tool starts writing a new file. Check a sample path with `git check-ignore -v`. Review `git ls-files` too. Ignore rules do not remove files already tracked or protect a copied directory.

## Release gate

The target is **zero secrets and zero personally identifiable information (PII)**. From the public copy run:

```sh
git status --short --ignored
git diff --cached
PLAYBOOK_BLOCKLIST=scripts/blocklist.example.txt ./scripts/scan-public.sh
```

The command above uses the [sample word list](../scripts/blocklist.example.txt), which holds only fictional entries and only proves that the scanner runs. For a real release, set `PLAYBOOK_BLOCKLIST` to your own private word list kept outside this repository. With no setting, the scanner looks for its default private list and fails if that file is missing.

The [scanner](../scripts/scan-public.sh) reads a word list (a blocklist) and fails closed: if the blocklist is missing, unreadable, empty, or has an invalid pattern, or if the interpreter it needs is unavailable, or if any line of the list is not written as category, one tab, then a pattern, the scan stops and reports failure rather than passing silently, and a malformed line is reported with its line number. It walks every file in the working tree, including its own source, checking filenames and content for credential patterns, contact details, private names and businesses, machine paths, tailnet identifiers, private IP ranges, and prohibited punctuation. It also flags risky files such as private configuration and databases, symlinks, and unreadable paths. When the public copy is a Git repository, it also checks every commit reachable from any ref: author and committer emails and names, commit messages, and the full content of every blob in history, so a secret or a private detail removed from the current tree but still present in history is caught too.

Stop on any match. Remove private material from the release copy, replace examples with synthetic data, and rerun until you see `SCAN CLEAN: 0 matches`. Review the actual release files, history, screenshots, and archives by hand. Pattern checks can miss identifying context and cannot certify a release. Obtain [explicit approval](../01-org-and-governance/) for the reviewed version before publishing.
