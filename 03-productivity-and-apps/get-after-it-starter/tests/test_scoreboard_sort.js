/* Tests for scoreboard-sort.js. Run: node --test test_scoreboard_sort.js
   Finds the module next to this file, in ../static/, in ./static/, or at $SB_SORT_PATH. */
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const CANDIDATES = [
  process.env.SB_SORT_PATH,
  path.join(__dirname, "scoreboard-sort.js"),
  path.join(__dirname, "..", "static", "scoreboard-sort.js"),
  path.join(__dirname, "static", "scoreboard-sort.js"),
].filter(Boolean);
const found = CANDIDATES.find((file) => fs.existsSync(file));
if (!found) throw new Error("scoreboard-sort.js not found. Tried: " + CANDIDATES.join(", "));
const SbSort = require(found);

const COLS = [
  { key: "name", label: "Model", type: "string", kind: "text" },
  { key: "provider", label: "Provider", type: "string", kind: "text" },
  { key: "tier", label: "Tier", type: "number", kind: "rank", ascText: "Flagship first", descText: "Free preview first" },
  { key: "input", label: "Input $/1M", type: "number", kind: "price" },
  { key: "output", label: "Output $/1M", type: "number", kind: "price" },
  { key: "context", label: "Context", type: "number", kind: "context" },
  { key: "aa_index", label: "AA Index", type: "number", kind: "bench" },
  { key: "webdev_elo", label: "WebDev Elo", type: "number", kind: "bench" },
  { key: "local", label: "Local fit", type: "number", kind: "rank" },
  { key: "source", label: "Price source", type: "string", kind: "text" },
];

const ROWS = Object.freeze([
  { name: "Gamma", provider: "openai", tier: 1, input: 10, context: 1000000, aa_index: 9, webdev_elo: 1951, local: null, source: "openai.com" },
  { name: "alpha", provider: "Anthropic", tier: 0, input: 100, context: 200000, aa_index: 100, webdev_elo: null, local: 2, source: null },
  { name: "Beta", provider: "anthropic", tier: null, input: null, context: null, aa_index: 10, webdev_elo: "1,817", local: 0, source: "n/a" },
  { name: "Delta", provider: "Google", tier: 0, input: 9, context: 1000000, aa_index: NaN, webdev_elo: 1200, local: 1, source: "ai.google.dev" },
  { name: "Epsilon", provider: "", tier: 4, input: 0, context: 32768, aa_index: undefined, webdev_elo: "", local: 0, source: "anthropic.com" },
].map((row) => Object.freeze(row)));

const get = (row, key) => row[key];
const names = (rows) => rows.map((row) => row.name);
const sorted = (state) => names(SbSort.sortRows(ROWS, state, get, COLS));

test("isMissing covers null, undefined, NaN, empty and n/a", () => {
  for (const value of [null, undefined, NaN, "", "   ", "n/a", "N/A", " n/a "]) {
    assert.equal(SbSort.isMissing(value), true, String(value));
  }
  for (const value of [0, -1, "0", "x", false, 1951, "1,951"]) {
    assert.equal(SbSort.isMissing(value), false, String(value));
  }
});

test("numbers compare numerically, never as text", () => {
  assert.ok(SbSort.compare(9, 10, "asc", "number") < 0);
  assert.ok(SbSort.compare(10, 100, "asc", "number") < 0);
  assert.ok(SbSort.compare(100, 9, "asc", "number") > 0);
  assert.ok(SbSort.compare("9", "10", "asc", "number") < 0);
  assert.ok(SbSort.compare("1,951", 200, "asc", "number") > 0);
  assert.ok(SbSort.compare(1817, "1,951", "desc", "number") > 0);
  assert.equal(SbSort.compare(5, 5, "asc", "number"), 0);
});

test("missing values sort last in both directions", () => {
  for (const dir of ["asc", "desc"]) {
    assert.ok(SbSort.compare(null, 5, dir, "number") > 0, dir);
    assert.ok(SbSort.compare(5, NaN, dir, "number") < 0, dir);
    assert.ok(SbSort.compare("n/a", 0, dir, "number") > 0, dir);
    assert.ok(SbSort.compare("", "abc", dir, "string") > 0, dir);
    assert.ok(SbSort.compare("abc", undefined, dir, "string") < 0, dir);
    assert.equal(SbSort.compare(null, undefined, dir, "number"), 0, dir);
  }
});

test("strings compare case-insensitive and number-aware", () => {
  assert.ok(SbSort.compare("alpha", "Beta", "asc", "string") < 0);
  assert.ok(SbSort.compare("alpha", "Beta", "desc", "string") > 0);
  assert.ok(SbSort.compare("Model 9", "Model 10", "asc", "string") < 0);
  assert.equal(SbSort.compare("ABC", "abc", "asc", "string"), 0);
});

test("ties break by model name ascending, whatever the direction", () => {
  assert.ok(SbSort.compare(5, 5, "desc", "number", "b", "A") > 0);
  assert.ok(SbSort.compare(5, 5, "asc", "number", "a", "B") < 0);
  assert.ok(SbSort.compare(null, null, "desc", "number", "Alpha", "beta") < 0);
});

test("benchmark column: best first descending, missing last", () => {
  assert.deepEqual(sorted("aa_index:desc"), ["alpha", "Beta", "Gamma", "Delta", "Epsilon"]);
  assert.deepEqual(sorted("aa_index:asc"), ["Gamma", "Beta", "alpha", "Delta", "Epsilon"]);
});

test("comma numbers like 1,951 sort as plain numbers", () => {
  assert.deepEqual(sorted("webdev_elo:desc"), ["Gamma", "Beta", "Delta", "alpha", "Epsilon"]);
  assert.deepEqual(sorted("webdev_elo:asc"), ["Delta", "Beta", "Gamma", "alpha", "Epsilon"]);
});

test("price column: zero is a real value, null last", () => {
  assert.deepEqual(sorted("input:asc"), ["Epsilon", "Delta", "Gamma", "alpha", "Beta"]);
  assert.deepEqual(sorted({ key: "input", dir: "desc" }), ["alpha", "Gamma", "Delta", "Epsilon", "Beta"]);
});

test("name column is case-insensitive", () => {
  assert.deepEqual(sorted("name:asc"), ["alpha", "Beta", "Delta", "Epsilon", "Gamma"]);
  assert.deepEqual(sorted("name:desc"), ["Gamma", "Epsilon", "Delta", "Beta", "alpha"]);
});

test("provider ties fall back to name, empty provider last", () => {
  assert.deepEqual(sorted("provider:asc"), ["alpha", "Beta", "Delta", "Gamma", "Epsilon"]);
  assert.deepEqual(sorted("provider:desc"), ["Gamma", "Delta", "alpha", "Beta", "Epsilon"]);
});

test("context ties fall back to name", () => {
  assert.deepEqual(sorted("context:desc"), ["Delta", "Gamma", "alpha", "Epsilon", "Beta"]);
});

test("rank columns (tier, local fit): unranked last both ways", () => {
  assert.deepEqual(sorted("tier:asc"), ["alpha", "Delta", "Gamma", "Epsilon", "Beta"]);
  assert.deepEqual(sorted("tier:desc"), ["Epsilon", "Gamma", "alpha", "Delta", "Beta"]);
  assert.deepEqual(sorted("local:asc"), ["Beta", "Epsilon", "Delta", "alpha", "Gamma"]);
  assert.deepEqual(sorted("local:desc"), ["alpha", "Delta", "Beta", "Epsilon", "Gamma"]);
});

test("source column: n/a and null last", () => {
  assert.deepEqual(sorted("source:asc"), ["Delta", "Epsilon", "Gamma", "alpha", "Beta"]);
  assert.deepEqual(sorted("source:desc"), ["Gamma", "Epsilon", "Delta", "alpha", "Beta"]);
});

test("sortRows returns a new array and never mutates the input", () => {
  const before = names(ROWS);
  const out = SbSort.sortRows(ROWS, "aa_index:desc", get, COLS);
  assert.notEqual(out, ROWS);
  assert.deepEqual(names(ROWS), before);
  const copy = SbSort.sortRows(ROWS, null, get, COLS);
  assert.notEqual(copy, ROWS);
  assert.deepEqual(names(copy), before);
  assert.deepEqual(SbSort.sortRows(null, "name:asc", get, COLS), []);
});

test("firstDirection: benchmarks and context descending, prices and text ascending", () => {
  assert.equal(SbSort.firstDirection({ type: "number", kind: "bench" }), "desc");
  assert.equal(SbSort.firstDirection({ type: "number", kind: "context" }), "desc");
  assert.equal(SbSort.firstDirection({ type: "number", kind: "price" }), "asc");
  assert.equal(SbSort.firstDirection({ type: "string", kind: "text" }), "asc");
  assert.equal(SbSort.firstDirection({ type: "number", kind: "rank" }), "asc");
  assert.equal(SbSort.firstDirection({ type: "number" }), "desc");
  assert.equal(SbSort.firstDirection({ type: "string" }), "asc");
  assert.equal(SbSort.firstDirection({ type: "number", kind: "bench", firstDir: "asc" }), "asc");
  assert.equal(SbSort.firstDirection(undefined), "asc");
});

test("nextSort: new column uses its first direction, same column reverses", () => {
  let state = SbSort.nextSort({ key: "name", dir: "asc" }, "aa_index", COLS);
  assert.deepEqual(state, { key: "aa_index", dir: "desc" });
  state = SbSort.nextSort(state, "aa_index", COLS);
  assert.deepEqual(state, { key: "aa_index", dir: "asc" });
  state = SbSort.nextSort(state, "aa_index", COLS);
  assert.deepEqual(state, { key: "aa_index", dir: "desc" });
  assert.deepEqual(SbSort.nextSort("aa_index:desc", "input", COLS), { key: "input", dir: "asc" });
  assert.deepEqual(SbSort.nextSort("input:asc", "input", COLS), { key: "input", dir: "desc" });
  assert.deepEqual(SbSort.nextSort("name:asc", "name", COLS), { key: "name", dir: "desc" });
  assert.deepEqual(SbSort.nextSort(null, "context", COLS), { key: "context", dir: "desc" });
  assert.deepEqual(SbSort.nextSort(null, "unknown", COLS), { key: "unknown", dir: "asc" });
});

test("parseSort reads strings and objects", () => {
  assert.deepEqual(SbSort.parseSort("aa_index:desc"), { key: "aa_index", dir: "desc" });
  assert.deepEqual(SbSort.parseSort("name"), { key: "name", dir: "asc" });
  assert.deepEqual(SbSort.parseSort({ key: "input", dir: "sideways" }), { key: "input", dir: "asc" });
  assert.equal(SbSort.parseSort(""), null);
  assert.equal(SbSort.parseSort(null), null);
});

test("sortOptions builds first-direction-first pairs with readable labels", () => {
  const picked = COLS.filter((col) => ["name", "tier", "input", "context", "aa_index"].includes(col.key));
  const options = SbSort.sortOptions(picked);
  assert.deepEqual(options.map((option) => option.value), [
    "name:asc", "name:desc", "tier:asc", "tier:desc", "input:asc", "input:desc",
    "context:desc", "context:asc", "aa_index:desc", "aa_index:asc",
  ]);
  assert.deepEqual(options.map((option) => option.label), [
    "Model, A to Z", "Model, Z to A", "Tier, Flagship first", "Tier, Free preview first",
    "Input $/1M, low to high", "Input $/1M, high to low", "Context, largest first", "Context, smallest first",
    "AA Index, high to low", "AA Index, low to high",
  ]);
});
