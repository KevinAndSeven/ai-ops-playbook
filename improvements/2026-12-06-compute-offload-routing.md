# Compute offload and routing | 2026-12-06

Related guides include [routing](../02-efficiency-and-routing/) and [governance](../01-org-and-governance/).

## Problem

Waiting for a large research pass or a test suite made it hard to keep a conversation moving. A provider outage could also stall unrelated work.

## Change

Grok Bot keeps the conversation and delegates longer jobs to a local computer. Each handoff describes the question, permitted inputs, expected output, and how to check it. The requesting assistant reviews the result and brings back a short answer with the supporting files.

| Job | Example route | Check before reporting back |
| --- | --- | --- |
| Research | Gemini CLI or Claude with approved public material | Open the cited sources and confirm the key claims |
| Code | Codex or Claude CLI in a scoped checkout | Review the diff and run the relevant tests |
| Draft | A local model or an approved Claude or Gemini session | Check facts, audience, and wording before human review |

A CLI running locally can still transmit prompts to a provider. Keep local-only inputs on a local model. If a service is unavailable, reuse the same brief with another permitted tool. If none qualifies, report the block. This keeps the choice of provider reversible without relaxing privacy rules.

## Check

Try a public comparison task while continuing the chat. Ask a follow-up before the research finishes. Then try the same brief with a second tool and check both answers against the original sources. This is a routing practice readers can adopt independently of the list app.
