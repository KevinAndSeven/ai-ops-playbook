# Operational hardening | 2026-12-12

Related guides include [reliability](../05-reliability-and-security/) and [reporting](../04-dashboards-and-reporting/).

## Problem

A scheduled job can exit successfully while leaving an old backup in place. A clean Git status can also hide local files that would travel with a copied folder.

## Change

- Automated sweeps back up approved code repositories to private GitHub destinations. Check repository visibility and compare the destination commit with the intended revision. Keep personal databases and credentials out of these copies.
- Verify each result before calling it done. Read a saved task back by ID, inspect the next scheduled run, or restore a backup into temporary storage. A failed check leaves the job open.
- Run the [public scanner](../scripts/scan-public.sh) before publishing. It checks the working tree, including ignored files, for credentials, local identifiers, contact details, and private terms. A match stops the release for review.

The private sweep belongs to the operating environment. This showcase includes the scanner and the list's local backup tools. Neither publishes anything.

## Check

Run `./scripts/scan-public.sh` from a clean checkout and expect `SCAN CLEAN: 0 matches`. In a disposable copy, add an empty file named `.env` and rerun the check. Expect exit status 1. Remove the fixture, scan again, and review the file list, history, and any images or archives by hand.
