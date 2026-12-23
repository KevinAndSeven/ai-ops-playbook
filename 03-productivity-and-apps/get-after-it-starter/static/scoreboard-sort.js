/* Pure sort helpers for the Scoreboard "All models" table.
   No DOM. Loads as window.SbSort in a browser and as module.exports in node. */
(function (root, factory) {
  "use strict";
  const api = factory();
  if (typeof module === "object" && module && module.exports) module.exports = api;
  else if (root) root.SbSort = api;
})(typeof window !== "undefined" ? window : (typeof globalThis !== "undefined" ? globalThis : this), function () {
  "use strict";

  const MISSING_TEXT = new Set(["", "n/a"]);

  // Missing means: null, undefined, NaN, "" or "n/a" (any case, spaces trimmed).
  const isMissing = (value) => {
    if (value === null || value === undefined) return true;
    if (typeof value === "number") return Number.isNaN(value);
    if (typeof value === "string") return MISSING_TEXT.has(value.trim().toLowerCase());
    return false;
  };

  // Numbers stay numbers. Text such as "1,951", "$2.50" or "65.8%" is read as a plain number.
  // Anything that is not a number comes back as NaN, which sorts as missing.
  const toNumber = (value) => {
    if (typeof value === "number") return value;
    if (typeof value !== "string") return NaN;
    const cleaned = value.replace(/[,\s$%]/g, "");
    return cleaned === "" ? NaN : Number(cleaned);
  };

  const textCompare = (a, b) =>
    String(a).toLowerCase().localeCompare(String(b).toLowerCase(), "en", { numeric: true });

  // compare(a, b, dir, type[, nameA, nameB])
  // Missing values always sort last, in both directions. Numbers compare as numbers, never as text.
  // Strings compare case-insensitive with numeric awareness. Ties break by name, A to Z.
  const compare = (a, b, dir, type, nameA, nameB) => {
    const sign = dir === "desc" ? -1 : 1;
    const numeric = type === "number";
    const x = numeric ? (isMissing(a) ? NaN : toNumber(a)) : a;
    const y = numeric ? (isMissing(b) ? NaN : toNumber(b)) : b;
    const xMissing = numeric ? Number.isNaN(x) : isMissing(x);
    const yMissing = numeric ? Number.isNaN(y) : isMissing(y);
    if (xMissing !== yMissing) return xMissing ? 1 : -1;
    let result = 0;
    if (!xMissing) {
      result = numeric ? (x < y ? -1 : x > y ? 1 : 0) : textCompare(x, y);
      result = result * sign;
    }
    if (result) return result;
    if (nameA === undefined && nameB === undefined) return 0;
    return textCompare(isMissing(nameA) ? "" : nameA, isMissing(nameB) ? "" : nameB);
  };

  // Which way a column sorts on its first click.
  // Benchmarks and context: best first (descending). Prices: cheapest first. Text and ranks: ascending.
  const DESC_KINDS = new Set(["bench", "benchmark", "context"]);
  const ASC_KINDS = new Set(["price", "text", "rank"]);
  const firstDirection = (colDef) => {
    if (!colDef) return "asc";
    if (colDef.firstDir === "asc" || colDef.firstDir === "desc") return colDef.firstDir;
    if (DESC_KINDS.has(colDef.kind)) return "desc";
    if (ASC_KINDS.has(colDef.kind)) return "asc";
    return colDef.type === "number" ? "desc" : "asc";
  };

  // Accepts "key:dir" or {key, dir}. Returns {key, dir} or null.
  const parseSort = (value) => {
    let key = null;
    let dir = null;
    if (typeof value === "string") {
      const at = value.lastIndexOf(":");
      key = at > 0 ? value.slice(0, at) : value;
      dir = at > 0 ? value.slice(at + 1) : "asc";
    } else if (value && typeof value === "object") {
      key = value.key;
      dir = value.dir;
    }
    if (typeof key !== "string" || !key) return null;
    return { key, dir: dir === "desc" ? "desc" : "asc" };
  };

  const findColumn = (colDefs, key) =>
    (Array.isArray(colDefs) ? colDefs.find((col) => col && col.key === key) : null) || null;

  // Clicking a new column starts in its first direction. Clicking the active column reverses it.
  const nextSort = (current, key, colDefs) => {
    const now = parseSort(current);
    if (now && now.key === key) return { key, dir: now.dir === "asc" ? "desc" : "asc" };
    return { key, dir: firstDirection(findColumn(colDefs, key)) };
  };

  // Returns a new sorted array. The input array and its rows are never changed.
  // getValue(row, key) gives the sort value; getValue(row, "name") (or row.name) breaks ties.
  const sortRows = (rows, sortState, getValue, colDefs) => {
    const list = Array.isArray(rows) ? rows.slice() : [];
    const state = parseSort(sortState);
    if (!state || typeof getValue !== "function") return list;
    const col = findColumn(colDefs, state.key);
    const type = col && col.type === "number" ? "number" : "string";
    const nameOf = (row) => {
      const value = getValue(row, "name");
      if (!isMissing(value)) return value;
      return row && !isMissing(row.name) ? row.name : "";
    };
    const decorated = list.map((row, index) => ({ row, index, value: getValue(row, state.key), name: nameOf(row) }));
    decorated.sort((p, q) => compare(p.value, q.value, state.dir, type, p.name, q.name) || p.index - q.index);
    return decorated.map((item) => item.row);
  };

  // Words for the Sort-by select. A column can override them with ascText / descText.
  const DIRECTION_TEXT = {
    text: { asc: "A to Z", desc: "Z to A" },
    price: { asc: "low to high", desc: "high to low" },
    context: { asc: "smallest first", desc: "largest first" },
    number: { asc: "low to high", desc: "high to low" },
  };
  const optionLabel = (colDef, dir) => {
    const way = dir === "desc" ? "desc" : "asc";
    const custom = way === "asc" ? colDef.ascText : colDef.descText;
    const words = DIRECTION_TEXT[colDef.kind] || (colDef.type === "number" ? DIRECTION_TEXT.number : DIRECTION_TEXT.text);
    return (colDef.label || colDef.key) + ", " + (custom || words[way]);
  };

  // Two options per column, first-click direction first: [{value: "key:dir", label}].
  const sortOptions = (colDefs) => (Array.isArray(colDefs) ? colDefs : []).flatMap((col) => {
    const first = firstDirection(col);
    const second = first === "asc" ? "desc" : "asc";
    return [first, second].map((dir) => ({ value: col.key + ":" + dir, label: optionLabel(col, dir) }));
  });

  return { isMissing, toNumber, compare, firstDirection, parseSort, nextSort, sortRows, optionLabel, sortOptions };
});
