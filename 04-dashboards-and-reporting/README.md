# Dashboards and reporting

A morning brief should answer three questions. What changed overnight? What needs a decision today? What can wait? Keep the underlying evidence available for anyone who needs to follow up.

## Build a live team view

Use one writer and one JSON file per role. A worker might write this single line to `reports.json`.

```json
{"role":"reports","state":"blocked","updated_at":"2026-12-12T12:15:00Z","summary":"Waiting for calendar refresh"}
```

1. Write the complete record to a unique temporary file in the destination directory. Close it and atomically replace the previous file with `os.replace`. Readers see either complete version.
2. Have a collector read only the expected filenames. Validate each role, timestamp, and state (`working`, `idle`, or `blocked`). Flag malformed or missing records as unknown. If workers refresh every minute, mark records older than three minutes stale.
3. Render a read-only table with role, state, age, and blocker. Sort blockers first. Omit the summary for private roles. Keep raw messages, credentials, and personal details out of status files.
4. Build the digest from a timestamped snapshot. Keep last-known values visibly dated when a source fails. A missing calendar feed cannot tell you that the day is free.

## From daily brief to executive digest

Combine the snapshot with authorized calendar events, flagged mail, deadlines, and open tasks. Collapse duplicates by task ID. Lead with the nearest decision and ask one question at a time. Save the answer and assign any desk work to an owner.

For an executive digest, keep only changes that affect the plan, the recommended decision, and the next check. For example:

> Two rooms are available. The smaller room fits the current group and costs less. Should we ask for a hold before noon? The coordinator will recheck availability at 11. No booking has been made.

## Verify before reporting done

Read a new task back by ID. Inspect the scheduler's next run after a change. Restore a backup to temporary storage before calling it usable. Record the check and time privately. If verification fails, keep the item open and say what evidence is missing.

Try stopping a sample writer for four minutes. The board should show stale data and the next brief should mention the gap. See [operational hardening](../improvements/2026-12-12-operational-hardening.md).
