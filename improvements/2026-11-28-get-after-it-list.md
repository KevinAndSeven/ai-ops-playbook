# Get After It | 2026-11-28

Related guides include [productivity](../03-productivity-and-apps/) and [workflows](../06-operations-and-workflows/).

## Problem

A morning conversation can settle a decision in seconds. The follow-up might need a keyboard, a document, and half an hour. Those actions were easy to lose in a transcript.

## Change

The assistant can [submit a confirmed task](../03-productivity-and-apps/get-after-it-starter/BOT_GUIDE.md) directly or queue a note for review. Today limits work in progress to three open must-dos by default. A fourth request saves the task as ordinary work and marks the priority request so it can be reconsidered. Later holds work outside today's queue.

At the next day boundary, open items carry forward. The count of days rolled makes repeatedly postponed work visible. The planner connects a day's targets to weekly work and 13-week goals. Linking an existing task avoids keeping two copies of the same action.

SQLite holds tasks, event history, intake, and planner records locally. The [starter](../03-productivity-and-apps/get-after-it-starter/) makes compressed database and task snapshots at startup and daily while running. The short daily export is useful for a briefing. Use the database snapshot for recovery.

## Check

Add four synthetic must-dos. Expect three active priorities and one item marked as wanted. Complete one and promote the fourth. Run `python3 -m unittest tests.test_rollover tests.test_export_backup` from the starter to check rollover and restore using temporary data.
