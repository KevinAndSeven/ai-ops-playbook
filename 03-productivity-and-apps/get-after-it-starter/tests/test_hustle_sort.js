/* Tests for hustle-sort.js. Run: node --test test_hustle_sort.js
   Finds the module next to this file, in ../static/, in ./static/, or at $HUSTLE_SORT_PATH. */
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const CANDIDATES = [
  process.env.HUSTLE_SORT_PATH,
  path.join(__dirname, "hustle-sort.js"),
  path.join(__dirname, "..", "static", "hustle-sort.js"),
  path.join(__dirname, "static", "hustle-sort.js"),
].filter(Boolean);
const found = CANDIDATES.find((file) => fs.existsSync(file));
if (!found) throw new Error("hustle-sort.js not found. Tried: " + CANDIDATES.join(", "));
const HustleSort = require(found);

function hustle(overrides) {
  return Object.assign({
    id: 1, name: "Untitled", status: "Working", sort_order: 1,
    one_liner: null, status_line: null, next_step: null, next_step_due: null,
    blocker: null, owner: null, notes: null,
    leading_metric: null, financial_model: null,
  }, overrides);
}

class FakeStorage {
  constructor() { this.map = new Map(); }
  getItem(key) { return this.map.has(key) ? this.map.get(key) : null; }
  setItem(key, value) { this.map.set(key, String(value)); }
}

class ThrowingStorage {
  getItem() { throw new Error("blocked"); }
  setItem() { throw new Error("blocked"); }
}

// localStorage key / fallback ------------------------------------------------

test("getMode defaults to status when storage is missing, empty, or invalid", () => {
  assert.equal(HustleSort.getMode(null), "status");
  assert.equal(HustleSort.getMode(new FakeStorage()), "status");
  const bad = new FakeStorage();
  bad.setItem(HustleSort.STORAGE_KEY, "nonsense");
  assert.equal(HustleSort.getMode(bad), "status");
  assert.equal(HustleSort.getMode(new ThrowingStorage()), "status");
});

test("setMode / getMode round-trip for every valid mode, and reject bad ones", () => {
  const storage = new FakeStorage();
  for (const mode of HustleSort.MODES) {
    HustleSort.setMode(storage, mode);
    assert.equal(HustleSort.getMode(storage), mode);
  }
  HustleSort.setMode(storage, "manual");
  HustleSort.setMode(storage, "not-a-mode");
  assert.equal(HustleSort.getMode(storage), "manual", "an invalid mode must not overwrite the stored one");
  assert.equal(storage.getItem(HustleSort.STORAGE_KEY), "manual");
});

test("setMode never throws when storage is unavailable", () => {
  assert.doesNotThrow(() => HustleSort.setMode(new ThrowingStorage(), "alpha"));
  assert.doesNotThrow(() => HustleSort.setMode(null, "alpha"));
});

// Status mode: grouped, manual order inside each group -----------------------

test("status mode groups Working/Building/Backlog and sorts each by sort_order", () => {
  const hustles = [
    hustle({id: 1, name: "B", status: "Backlog", sort_order: 2}),
    hustle({id: 2, name: "A", status: "Working", sort_order: 2}),
    hustle({id: 3, name: "C", status: "Backlog", sort_order: 1}),
    hustle({id: 4, name: "D", status: "Working", sort_order: 1}),
    hustle({id: 5, name: "Z", status: "Archived", sort_order: 1}),
  ];
  const view = HustleSort.buildView(hustles, "status", "");
  assert.equal(view.mode, "status");
  assert.equal(view.searchActive, false);
  assert.deepEqual(view.groups.map((g) => g.key), ["Working", "Building", "Backlog"]);
  assert.deepEqual(view.groups[0].items.map((i) => i.id), [4, 2]);
  assert.deepEqual(view.groups[1].items, []);
  assert.deepEqual(view.groups[2].items.map((i) => i.id), [3, 1]);
  // Archived never appears in the main list outside of a search.
  assert.ok(!view.groups.some((g) => g.key === "Archived"));
});

test("manual order ties (same sort_order) break by id", () => {
  const hustles = [
    hustle({id: 9, name: "X", status: "Working", sort_order: 5}),
    hustle({id: 3, name: "Y", status: "Working", sort_order: 5}),
  ];
  const view = HustleSort.buildView(hustles, "status", "");
  assert.deepEqual(view.groups[0].items.map((i) => i.id), [3, 9]);
});

// Due date mode ---------------------------------------------------------------

test("due date mode is flat, soonest first, undated last, ties A to Z", () => {
  const hustles = [
    hustle({id: 1, name: "Zebra", status: "Backlog", next_step_due: "2026-01-05"}),
    hustle({id: 2, name: "Apple", status: "Working", next_step_due: null}),
    hustle({id: 3, name: "Mango", status: "Building", next_step_due: "2026-01-01"}),
    hustle({id: 4, name: "banana", status: "Backlog", next_step_due: null}),
    hustle({id: 5, name: "Kiwi", status: "Working", next_step_due: "2026-01-01"}),
    hustle({id: 6, name: "Archie", status: "Archived", next_step_due: "2025-01-01"}),
  ];
  const view = HustleSort.buildView(hustles, "due", "");
  assert.equal(view.groups.length, 1);
  assert.equal(view.groups[0].key, null);
  // Archived is excluded outside of a search; Kiwi/Mango tie on date, break A to Z.
  assert.deepEqual(view.groups[0].items.map((i) => i.name), ["Kiwi", "Mango", "Zebra", "Apple", "banana"]);
});

// Alphabetical mode -------------------------------------------------------------

test("alphabetical mode is flat, case-insensitive A to Z", () => {
  const hustles = [
    hustle({id: 1, name: "banana", status: "Backlog"}),
    hustle({id: 2, name: "Apple", status: "Working"}),
    hustle({id: 3, name: "cherry", status: "Building"}),
    hustle({id: 4, name: "Archived one", status: "Archived"}),
  ];
  const view = HustleSort.buildView(hustles, "alpha", "");
  assert.deepEqual(view.groups[0].items.map((i) => i.name), ["Apple", "banana", "cherry"]);
});

// Manual ("Your order") mode ----------------------------------------------------

test("manual mode is a flat list, status-major then by sort_order within each status", () => {
  // sort_order deliberately does NOT align with status order here: Backlog's sort_order (1) is
  // lower than Working's (9). Your order must still read Working, Building, Backlog (matching
  // hustle.list_hustles's own "manual" ordering), because sort_order is only ever meaningful
  // within one status group (see hustle.reorder) -- comparing it raw, across groups, breaks the
  // moment more than one group has ever been reordered (every /api/hustles/reorder call
  // renumbers its own group back to 1..N, so two groups routinely end up with overlapping
  // small sort_order ranges).
  const hustles = [
    hustle({id: 1, name: "Third", status: "Backlog", sort_order: 1}),
    hustle({id: 2, name: "First", status: "Working", sort_order: 9}),
    hustle({id: 3, name: "Second", status: "Building", sort_order: 2}),
    hustle({id: 4, name: "Excluded", status: "Archived", sort_order: 0}),
  ];
  const view = HustleSort.buildView(hustles, "manual", "");
  const flat = view.groups.flatMap((g) => g.items);
  assert.deepEqual(flat.map((i) => i.name), ["First", "Second", "Third"]);
});

test("manual mode is immune to sort_order ranges colliding across two already-reordered groups", () => {
  // Reproduces the exact scenario a persisted drag produces: Working and Backlog have each
  // been reordered at least once, so both now hold overlapping sort_order values (1..N).
  const hustles = [
    hustle({id: 1, name: "Work A", status: "Working", sort_order: 1}),
    hustle({id: 2, name: "Work B", status: "Working", sort_order: 2}),
    hustle({id: 3, name: "Back A", status: "Backlog", sort_order: 1}),
    hustle({id: 4, name: "Back B", status: "Backlog", sort_order: 2}),
  ];
  const view = HustleSort.buildView(hustles, "manual", "");
  const flat = view.groups.flatMap((g) => g.items);
  assert.deepEqual(flat.map((i) => i.id), [1, 2, 3, 4], "Working must stay before Backlog despite colliding sort_order values");
});

test("idsByStatus splits an ordered list into per-status id arrays, preserving order", () => {
  const ordered = [
    hustle({id: 10, status: "Working"}),
    hustle({id: 11, status: "Backlog"}),
    hustle({id: 12, status: "Working"}),
    hustle({id: 13, status: "Building"}),
  ];
  assert.deepEqual(HustleSort.idsByStatus(ordered), {
    Working: [10, 12],
    Backlog: [11],
    Building: [13],
  });
});

// Archived exclusion ------------------------------------------------------------

test("archived hustles are excluded from the main list in every mode when not searching", () => {
  const hustles = [
    hustle({id: 1, name: "Alive", status: "Working"}),
    hustle({id: 2, name: "Dead", status: "Archived"}),
  ];
  for (const mode of HustleSort.MODES) {
    const view = HustleSort.buildView(hustles, mode, "");
    const allItems = view.groups.flatMap((g) => g.items);
    assert.ok(!allItems.some((i) => i.status === "Archived"), mode);
  }
});

// Drag handle gating --------------------------------------------------------------

test("drag is enabled only in status and manual modes, and never while searching", () => {
  assert.equal(HustleSort.dragEnabled("status", false), true);
  assert.equal(HustleSort.dragEnabled("manual", false), true);
  assert.equal(HustleSort.dragEnabled("due", false), false);
  assert.equal(HustleSort.dragEnabled("alpha", false), false);
  assert.equal(HustleSort.dragEnabled("status", true), false);
  assert.equal(HustleSort.dragEnabled("manual", true), false);
});

// Search ---------------------------------------------------------------------------

test("search matches name, one_liner, status_line, metric name/unit, next_step, blocker, owner, notes, financial_model text", () => {
  const cases = [
    hustle({name: "Candle shop"}),
    hustle({one_liner: "Hand-poured candles"}),
    hustle({status_line: "Waiting on candle wax"}),
    hustle({leading_metric: {name: "Wax orders", unit: "candles/mo"}}),
    hustle({next_step: "Order more candle wicks"}),
    hustle({blocker: "candle supplier is slow"}),
    hustle({owner: "Candle lead"}),
    hustle({notes: "candle margins look good"}),
    hustle({financial_model: {unit_label: "candle sold", year1_notes: "candle assumptions"}}),
  ];
  for (const item of cases) {
    assert.equal(HustleSort.matchesQuery(item, "candle"), true, JSON.stringify(item));
  }
  assert.equal(HustleSort.matchesQuery(hustle({name: "Nothing matches"}), "candle"), false);
});

test("search is case-insensitive", () => {
  assert.equal(HustleSort.matchesQuery(hustle({name: "Candle Shop"}), "CANDLE"), true);
  assert.equal(HustleSort.matchesQuery(hustle({name: "candle shop"}), "Shop"), true);
});

test("multiple words AND: every word must match somewhere in the card", () => {
  const item = hustle({name: "Candle shop", owner: "Alex"});
  assert.equal(HustleSort.matchesQuery(item, "candle alex"), true);
  assert.equal(HustleSort.matchesQuery(item, "candle nobody"), false);
  assert.equal(HustleSort.matchesQuery(item, "   candle   alex  "), true);
});

test("an empty or whitespace-only query matches everything and is not search-active", () => {
  const item = hustle({name: "Anything"});
  assert.equal(HustleSort.matchesQuery(item, ""), true);
  assert.equal(HustleSort.matchesQuery(item, "   "), true);
  const view = HustleSort.buildView([item], "status", "   ");
  assert.equal(view.searchActive, false);
});

test("match count and total for 'Showing X of Y'", () => {
  const hustles = [
    hustle({id: 1, name: "Candle shop", status: "Working"}),
    hustle({id: 2, name: "Soap shop", status: "Backlog"}),
    hustle({id: 3, name: "Candle supplies", status: "Archived"}),
  ];
  const view = HustleSort.buildView(hustles, "status", "candle");
  assert.equal(view.matches, 2);
  assert.equal(view.total, 3);
});

test("search auto-expands and surfaces matching Backlog and Archived hustles", () => {
  const hustles = [
    hustle({id: 1, name: "Candle in backlog", status: "Backlog", sort_order: 1}),
    hustle({id: 2, name: "Candle archived", status: "Archived", sort_order: 1}),
    hustle({id: 3, name: "Not a match", status: "Working", sort_order: 1}),
  ];
  const view = HustleSort.buildView(hustles, "status", "candle");
  const backlog = view.groups.find((g) => g.key === "Backlog");
  const archived = view.groups.find((g) => g.key === "Archived");
  assert.ok(backlog && backlog.items.some((i) => i.id === 1));
  assert.ok(archived && archived.items.some((i) => i.id === 2));
  // Status mode group order stays Working -> Building -> Backlog -> Archived.
  assert.deepEqual(view.groups.map((g) => g.key), ["Working", "Building", "Backlog", "Archived"]);
});

test("Archived group is omitted in status mode search when it has no matches", () => {
  const hustles = [
    hustle({id: 1, name: "Candle backlog", status: "Backlog"}),
    hustle({id: 2, name: "No match archived", status: "Archived"}),
  ];
  const view = HustleSort.buildView(hustles, "status", "candle");
  assert.ok(!view.groups.some((g) => g.key === "Archived"));
});

test("search results in the flat modes follow the chosen sort and include backlog/archived matches", () => {
  const hustles = [
    hustle({id: 1, name: "Candle Zeta", status: "Backlog", next_step_due: "2026-03-01"}),
    hustle({id: 2, name: "Candle Alpha", status: "Archived", next_step_due: "2026-01-01"}),
    hustle({id: 3, name: "Candle Mid", status: "Working", next_step_due: null}),
  ];
  const alpha = HustleSort.buildView(hustles, "alpha", "candle");
  assert.deepEqual(alpha.groups[0].items.map((i) => i.name), ["Candle Alpha", "Candle Mid", "Candle Zeta"]);
  const due = HustleSort.buildView(hustles, "due", "candle");
  assert.deepEqual(due.groups[0].items.map((i) => i.id), [2, 1, 3]);
});

test("empty state: zero matches reports matches of 0", () => {
  const hustles = [hustle({id: 1, name: "Soap"})];
  const view = HustleSort.buildView(hustles, "status", "candle");
  assert.equal(view.matches, 0);
  assert.equal(view.searchActive, true);
});

test("drag is disabled for every mode while a search is active", () => {
  for (const mode of HustleSort.MODES) {
    assert.equal(HustleSort.dragEnabled(mode, true), false, mode);
  }
});
