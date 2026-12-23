# Hustle: a side-project tracker

The [Hustle](http://127.0.0.1:8787/hustle) tab tracks side projects as cards: a status, a next
step, money in and out, free-form notes, and an optional one-line pitch, financial model and
leading metric. It is always on, with no feature flag, the same as the Scoreboard tab. Writes
need the same local token every other API route needs (see "First run" in [README.md](README.md)).

## Statuses

Each hustle has one `status`: **Working**, **Building**, **Backlog**, or **Archived**. The page
sorts and groups by it. There is no hard delete: set `status` to `Archived` to retire a card, and
a **Restore** button on an archived card brings it back to the status it had right before it was
archived (exposed on `GET` as `restore_status`; `null` unless the card is archived).

Reordering (drag, or `POST /api/hustles/reorder`) is scoped to one status group at a time, so a
drag can never silently move a card into a different status.

## Card fields

| Field | Notes |
| --- | --- |
| `name` | Required, up to 120 characters, unique (case-insensitive) |
| `status_line` | Short free-text status, e.g. "Waiting on a supplier" |
| `next_step` | What happens next |
| `next_step_due` | `YYYY-MM-DD`, or `null` |
| `owner` | Who is driving it |
| `blocker` | Non-empty text marks the card blocked |
| `cash_in`, `cash_out` | Dollars; `null` or `""` means unknown, not zero. `net` is derived and is `null` when either side is unknown |
| `notes` | Free text, replaced or appended to (see below) |
| `one_liner` | Up to 240 characters, shown under the title |
| `financial_model` | Optional object: `unit_price`, `unit_cost`, `unit_margin`, `target_units`, `year1_revenue`, `year1_net_profit` (dollars, except `target_units`), plus `unit_label` and `year1_notes` (text) |
| `leading_metric` | Optional object: `name`, `current`, `year1_target` (a number or short text like `"12k"`), `unit` |

Derived fields on every `GET`: `blocked` (non-empty `blocker`), `stale` (no update in more than 7
days), `age_days`, `due_overdue` (never true once a card is archived), `last_updated`.

`financial_model` and `leading_metric` are saved as a **partial merge** on update: send only the
sub-fields you want to change, and the rest keep their stored values. Send the whole field as
`null` to clear it entirely.

## API

Same auth as the rest of this app: reads need the session header or bearer token (see
README.md); writes additionally need `X-GAIL: 1` and `Content-Type: application/json`.

| Method and path | Body | Result |
| --- | --- | --- |
| `GET /api/hustles` | | `{hustles[], sort_mode, statuses[], stale_days, counts}` in effective order |
| `GET /api/hustles/<id>` | | `{hustle}` |
| `POST /api/hustles` | `name` required; any other card field optional | `201 {hustle}` |
| `POST /api/hustles/<id>` | Any subset of the card fields (not empty); `""` or `null` clears a field | `{hustle}` |
| `PATCH /api/hustles/<id>` | Same body and result as `POST /api/hustles/<id>`; used by the page's inline rename control | `{hustle}` |
| `POST /api/hustles/<id>/notes` | `{"notes": "text"}` replaces, or `{"add": "text"}` appends a line `"YYYY-MM-DD HH:MM ET: text"` | `{hustle}` |
| `POST /api/hustles/reorder` | `{"status": "Working"\|"Building"\|"Backlog", "ids": [every id with that status, once]}` | list body, switches to manual order |
| `POST /api/hustles/sort` | `{"mode": "auto"}` or `{"mode": "manual"}` | list body |

Example, using the local token from `config.json` (see README.md for the full request pattern):

```python
request("/api/hustles", {"name": "Weekend furniture flips", "status": "Building", "cash_in": 180, "cash_out": 95})
request(f"/api/hustles/{hustle_id}", {"financial_model": {"unit_price": 150, "unit_cost": 60}})
request(f"/api/hustles/{hustle_id}/notes", {"add": "Listed the first piece"})
```

Errors are `{"message": "..."}` with 400 (validation), 403 (missing write header), 404 (unknown
id, or a path this API does not have), or 409 (duplicate name).

## The page

Four sort modes, remembered in `localStorage`: **Status** (grouped, with Backlog collapsed by
default), **Due date**, **Alphabetical**, and **Your order** (drag to reorder; a drag inside a
status group can never move a card to a different status). Search is live, client-side, and
matches name, one-liner, status line, next step, blocker, owner, notes, and the leading metric
and financial model's text fields.

## Sample data

[sample_data/hustle/seed.json](sample_data/hustle/seed.json) holds a handful of fictional example
projects (a dog-walking round, a furniture-flipping hobby, and so on). It is never loaded
automatically. To try it, start from an empty `hustles` table and run:

```sh
python3 hustle.py seed
```

The command loads the file only if the table is still empty, so it never overwrites real cards.
Copy the file's shape (a `hustles` list, or a bare list, of card objects) to seed your own data
from a script instead.
