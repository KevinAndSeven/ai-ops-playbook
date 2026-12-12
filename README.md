# AI Ops Playbook

`KevinAndSeven/ai-ops-playbook` is a running showcase of how I use Grok Bot and several AI tools as a personal operating system. It's for friends, family, and anyone curious about what happens between a conversation and a finished task.

Grok Bot acts as my chief of staff. It brings me one decision at a time, sends longer jobs to local compute or an approved AI tool, and checks the result. I decide what can leave my computer, approve spending and public releases, and send my own email.

## Table of Contents

| Start here | What you'll find |
| --- | --- |
| [01 Organization and governance](01-org-and-governance/) | Decide what an assistant can do on its own |
| [02 Efficiency and routing](02-efficiency-and-routing/) | Choose a model for a job and cap the cost |
| [03 Productivity and apps](03-productivity-and-apps/) | Try the local Get After It list and planner |
| [04 Dashboards and reporting](04-dashboards-and-reporting/) | Turn live status into a short morning brief |
| [05 Reliability and security](05-reliability-and-security/) | Practice recovery and check a public copy |
| [06 Operations and workflows](06-operations-and-workflows/) | Run async meetings, sort mail, and remember decisions |
| [Changelog](CHANGELOG.md) | See what changed, newest first |
| [Improvements](improvements/) | Read the problem, change, and test behind each update |
| [Public release scanner](scripts/scan-public.sh) | Inspect the checks that run before sharing |

## Try it tomorrow morning

Give your assistant a few non-sensitive notes and try this prompt from the [morning routine](01-org-and-governance/grokbot-org-playbook-public.md#5-daily-routines-and-the-morning-briefing).

> Ask me about one open decision at a time. Wait for my answer. If something needs a computer, suggest a short task title and let me confirm it. At the end, show me my three priorities and anything still waiting for a decision.

Put the three actions into [Get After It](03-productivity-and-apps/get-after-it-starter/). You can use it without an AI account. To try a handoff, [connect a local assistant](03-productivity-and-apps/get-after-it-starter/BOT_GUIDE.md), add one sample task, and refresh Today to verify it landed.

The starter and scanner are runnable. The other guides describe routines you can adapt using your own tools. Keep live data in a private copy and run `./scripts/scan-public.sh` before sharing.
