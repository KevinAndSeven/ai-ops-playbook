# Changelog

The [AI Ops Playbook](README.md) log follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Dated entries record changes to the operating routine and tools.

## Unreleased

- Organized the public guides around [governance](01-org-and-governance/), [routing](02-efficiency-and-routing/), [productivity](03-productivity-and-apps/), [reporting](04-dashboards-and-reporting/), [reliability](05-reliability-and-security/), and [workflows](06-operations-and-workflows/).

## [2026-12-13]

See [productivity](03-productivity-and-apps/) and [routing](02-efficiency-and-routing/).

### Added

- A [model scoreboard](03-productivity-and-apps/get-after-it-starter/README.md#model-scoreboard) page in the Get After It starter, with a Scoreboard tab, a sortable models table, tier classes, five benchmark columns (AA Index, BenchLM Coding, Terminal-Bench, BenchLM Agentic, WebDev Elo), a routing table and a changelog. It ships with example data built only from public sources, plus a check command and tests.

### Changed

- Redesigned the scoreboard page with clearer tiers, wider readable columns and a mobile layout.

## [2026-12-12]

See [reliability](05-reliability-and-security/) and [reporting](04-dashboards-and-reporting/).

### Added

- Automated backup sweeps for private GitHub repositories and a [pre-publication scan](scripts/scan-public.sh) for secrets and personal details.

### Changed

- Required a read-back or other direct check before reporting a job complete. See [operational hardening](improvements/2026-12-12-operational-hardening.md).

## [2026-12-06]

See [routing](02-efficiency-and-routing/) and [governance](01-org-and-governance/).

### Changed

- Moved long research, coding, and drafting jobs out of interactive chat. The [routing notes](improvements/2026-12-06-compute-offload-routing.md) cover local compute, Claude, Codex, Gemini, and fallback choices.

## [2026-11-28]

See [productivity](03-productivity-and-apps/) and [workflows](06-operations-and-workflows/).

### Added

- [Get After It](improvements/2026-11-28-get-after-it-list.md) brought desk tasks into a daily list with three active priorities, rollover, a planner, bot intake, and automatic SQLite backups.

[2026-12-13]: 03-productivity-and-apps/get-after-it-starter/README.md#model-scoreboard
[2026-12-12]: improvements/2026-12-12-operational-hardening.md
[2026-12-06]: improvements/2026-12-06-compute-offload-routing.md
[2026-11-28]: improvements/2026-11-28-get-after-it-list.md
