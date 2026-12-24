# AI Ops Playbook

A working playbook for owners and CEOs who run physical-product businesses and want AI agents to do real work. It shows how one hardware CEO sets the rules, assigns the jobs, and checks the results.

Grok Bot acts as my chief of staff. It brings me one decision at a time, sends longer jobs to my own computers or to an approved AI tool, and checks the result. I decide what can leave my computer, approve spending and public releases, and send my own email.

## Table of Contents

| Start here | What you'll find |
| --- | --- |
| [01 Organization and governance](01-org-and-governance/) | Decide what an assistant can do on its own |
| [02 Efficiency and routing](02-efficiency-and-routing/) | Choose which AI model (the AI program that does the work) handles a job, and cap the cost |
| [03 Productivity and apps](03-productivity-and-apps/) | Try the local Get After It list and planner |
| [04 Dashboards and reporting](04-dashboards-and-reporting/) | Turn live status into a short morning brief |
| [05 Reliability and security](05-reliability-and-security/) | Practice recovery and check a public copy |
| [06 Operations and workflows](06-operations-and-workflows/) | Run meetings in writing instead of live calls, sort mail, and remember decisions |
| [Changelog](CHANGELOG.md) | See what changed, newest first |
| [Improvements](improvements/) | Read the problem, change, and test behind each update |
| [Public release scanner](scripts/scan-public.sh) | Inspect the automatic check that looks for private details before sharing |

## Try it tomorrow morning

Give your assistant a few non-sensitive notes and try this instruction (a prompt) from the [morning routine](01-org-and-governance/grokbot-org-playbook-public.md#5-daily-routines-and-the-morning-briefing).

> Ask me about one open decision at a time. Wait for my answer. If something needs a computer, suggest a short task title and let me confirm it. At the end, show me my three priorities and anything still waiting for a decision.

Put the three actions into [Get After It](03-productivity-and-apps/get-after-it-starter/). You can use it without an AI account. To see an assistant add work for you, [connect an assistant that runs on your own computer](03-productivity-and-apps/get-after-it-starter/BOT_GUIDE.md), have it add one sample task, and refresh Today to check that the task arrived.

The starter app and the scanner are runnable. The other guides describe routines you can adapt using your own tools. Keep live data in a private copy and check it before sharing.

To try the [scanner](scripts/scan-public.sh) for the first time, run this from the top folder of this repository:

```sh
PLAYBOOK_BLOCKLIST=scripts/blocklist.example.txt ./scripts/scan-public.sh
```

Expect `SCAN CLEAN: 0 matches`. The [sample word list](scripts/blocklist.example.txt) uses only fictional names, so it only proves that the scanner runs. For real protection, keep your own private word list of names, businesses and projects outside the repository, and point `PLAYBOOK_BLOCKLIST` at that file instead. Each line of a word list holds a category, one tab, and a search pattern. A line that breaks this format now stops the scan instead of being skipped.
