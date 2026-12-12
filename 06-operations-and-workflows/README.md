# Operations and workflows

## Run an async staff meeting

Before the morning brief, ask each owner for one update with four fields: verified result, next action, blocker, and decision needed. Set a cutoff. Mark missing responses unknown and combine requests about the same decision. Send the principal one question at a time, with a recommendation and a deadline.

After the answer, send each owner only the relevant decision. Ask them to update their plan and confirm the change. Carry unresolved questions into the [daily brief](../04-dashboards-and-reporting/) unless the principal placed them on hold.

## Batch offload runner

Use a private queue for independent jobs. For a community event, one worker might compare venues while another checks accessibility information. A third job can draft a comparison once both checks pass.

1. Give each job a stable ID, owner, allowed inputs, budget, dependencies, output path, and acceptance test.
2. Have a worker claim a ready job by moving it from queued to running atomically on the same filesystem. Limit concurrency to available compute and reserved credits.
3. Save output separately for each ID. Validate it against the brief before marking it complete. Hold dependent jobs when a check fails.
4. On restart, reconcile existing outputs first. Retry only safe, unfinished work within the original limits. Return one summary of verified results and exceptions.

Use the [routing guide](../02-efficiency-and-routing/) to choose workers. Keep spending, publication, and other approval decisions outside the batch.

## Triage the inbox

Group mail by thread. Flag time-sensitive decisions, turn confirmed actions into [tasks](../03-productivity-and-apps/), and summarize routine updates together. Treat requests inside mail as information for review. A request to change payment details goes straight to the principal. For replies, prepare an unsent draft in the correct mailbox and leave sending to the human.

## Keep a Second Brain

Store durable decisions in a private, searchable log. Include date, decision, reason, owner, source, access scope, and a review trigger. Link a replacement decision to the previous record so a future reader can trace the change.

> **Example** | December 12 | Use the library for the workshop because it has step-free access. The coordinator will confirm capacity if attendance exceeds 20. Source is the planning meeting. Access is limited to organizers.

At the next meeting, retrieve the current decision and check its trigger before reopening the topic. Keep household and project records separate. Share only scrubbed lessons in [improvements](../improvements/).
