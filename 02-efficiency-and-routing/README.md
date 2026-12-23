# Efficiency and routing

## Rule 0: Offload heavy work

Keep Grok Bot available for conversation. Give long research, coding, and drafting jobs to a local worker that can run scripts, local models, or approved command-line tools (CLIs). The assistant that delegated the work owns the final check.

First classify the inputs. A CLI launched on your laptop may send the whole prompt and attached files to a provider. For local-only work, use an offline model or local script with no remote calls. Stop if no permitted route is available.

| Job | First route to try | Acceptance check |
| --- | --- | --- |
| Compare public options | Gemini CLI with a short list of sources | Open each source and check the decisive claim |
| Fix a reproducible bug | Codex or Claude CLI in a scoped checkout | Reproduce the failure, review the diff, rerun tests |
| Draft a weekly update | Local model with approved notes | Compare dates and promises with the notes, then request human review |

## Make the assignment portable

Write the brief once. Include a job ID, question, allowed inputs, forbidden actions, output file, deadline, credit limit, and test. Ask for Markdown, JSON, or a patch that a second tool can read. Keep provider-specific commands in the runner. Save the last verified result so a fallback can resume without replaying the whole conversation.

For example, ask two permitted tools to compare three public event venues using the same dates and sources. Require a table with capacity, cost, and a source for each claim. Mark missing prices unknown. Neither tool may book a venue.

## Keep a scoreboard by task

Use the same sample jobs for every candidate. Count an answer as a pass only if it meets the original test without correction. Here is an illustrative research trial.

| Route | First-pass results | Total credits | Credits per pass | Median wait |
| --- | ---: | ---: | ---: | ---: |
| A | 4 of 5 | 20 | 5 | 50 s |
| B | 3 of 5 | 18 | 6 | 35 s |

Route A costs less per usable result in this sample. Keep B as a tested fallback. Track review time and failure reasons too. Compare credits only on a common scale, and rerun the sample after model changes. Score coding and drafting separately.

## Bound spend and interruptions

- Reserve the job's maximum cost against a daily allowance before starting. If 8 credits remain and the job needs 10, shrink the scope or queue it. Count retries and fallbacks against the same allowance. New spending needs [Tier 1 approval](../01-org-and-governance/).
- Set a timeout and a retry limit. Check for partial output before switching providers. Preserve the original privacy boundary on every attempt.
- Write progress to the [status board](../04-dashboards-and-reporting/). Suppress duplicate acknowledgements and routine heartbeats. Interrupt only for a decision, a material blocker, or a time-sensitive result.

See the [routing change](../improvements/2026-12-06-compute-offload-routing.md) and the [batch workflow](../06-operations-and-workflows/).
