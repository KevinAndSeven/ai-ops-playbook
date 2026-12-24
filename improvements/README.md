# Improvements

These [AI Ops Playbook](../) notes record changes that made a daily routine easier to run or easier to trust.

- [December 12, 2026 · Operational hardening](2026-12-12-operational-hardening.md) | [reliability](../05-reliability-and-security/) and [reporting](../04-dashboards-and-reporting/)
- [December 6, 2026 · Compute offload and routing](2026-12-06-compute-offload-routing.md) | [routing](../02-efficiency-and-routing/) and [governance](../01-org-and-governance/)
- [November 28, 2026 · Get After It](2026-11-28-get-after-it-list.md) | [productivity](../03-productivity-and-apps/) and [workflows](../06-operations-and-workflows/)

## Adding a note

Link the relevant thematic guides below the title. Create `YYYY-MM-DD-short-title.md` with the date the change went into use. Use three headings.

1. **Problem**. Describe the interruption or failure in terms someone else could recognize.
2. **Change**. Explain the new behavior, what still needs human approval, and which parts readers can run here.
3. **Check**. Give a repeatable test and the result to look for. Record any limits on what it proves.

Link the note here and summarize it under Added, Changed, Fixed, or Security in the [changelog](../CHANGELOG.md). Keep upcoming work under Unreleased until it is in use. Replace private examples with synthetic ones, review the diff, and run `PLAYBOOK_BLOCKLIST=scripts/blocklist.example.txt ./scripts/scan-public.sh` from the root. The sample word list only proves that the scanner runs. Use your own private word list, kept outside the repository, for real protection.
