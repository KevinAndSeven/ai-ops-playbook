/* Pure sort + search helpers for the Hustle tab. No DOM.
   Loads as window.HustleSort in a browser and as module.exports in node. */
(function (root, factory) {
  "use strict";
  const api = factory();
  if (typeof module === "object" && module && module.exports) module.exports = api;
  else if (root) root.HustleSort = api;
})(typeof window !== "undefined" ? window : (typeof globalThis !== "undefined" ? globalThis : this), function () {
  "use strict";

  const STORAGE_KEY = "gai-hustle-sort";
  const MODES = ["status", "due", "alpha", "manual"];
  const DEFAULT_MODE = "status";
  const ACTIVE_STATUSES = ["Working", "Building", "Backlog"];

  // Falls back to "status" when storage is missing, throws (private mode), or holds
  // anything other than one of the 4 known modes.
  const getMode = (storage) => {
    try {
      const value = storage ? storage.getItem(STORAGE_KEY) : null;
      return MODES.includes(value) ? value : DEFAULT_MODE;
    } catch (_error) {
      return DEFAULT_MODE;
    }
  };

  const setMode = (storage, mode) => {
    if (!MODES.includes(mode) || !storage) return;
    try {
      storage.setItem(STORAGE_KEY, mode);
    } catch (_error) {
      // localStorage unavailable: the choice just won't persist.
    }
  };

  const lower = (value) => String(value === null || value === undefined ? "" : value).toLowerCase();

  const alphaCompare = (a, b) => lower(a).localeCompare(lower(b), "en", { numeric: true, sensitivity: "base" });

  const nameOf = (item) => (item && item.name) || "";

  // Ascending by sort_order, tied ids broken by id so the order is always deterministic even
  // when two hustles from different status groups happen to share a sort_order value.
  const manualCompare = (a, b) => {
    const orderA = Number(a && a.sort_order);
    const orderB = Number(b && b.sort_order);
    if (orderA !== orderB) return orderA < orderB ? -1 : 1;
    const idA = Number(a && a.id);
    const idB = Number(b && b.id);
    return idA < idB ? -1 : idA > idB ? 1 : 0;
  };

  // Soonest due date first; undated (null/empty) hustles sort last. Ties break A to Z by name.
  const dueCompare = (a, b) => {
    const dueA = (a && a.next_step_due) || null;
    const dueB = (b && b.next_step_due) || null;
    if (!dueA && !dueB) return alphaCompare(nameOf(a), nameOf(b)) || manualCompare(a, b);
    if (!dueA) return 1;
    if (!dueB) return -1;
    if (dueA < dueB) return -1;
    if (dueA > dueB) return 1;
    return alphaCompare(nameOf(a), nameOf(b)) || manualCompare(a, b);
  };

  const isActive = (item) => Boolean(item) && item.status !== "Archived";

  const sortByMode = (items, mode) => {
    const list = Array.isArray(items) ? items.slice() : [];
    if (mode === "alpha") list.sort((a, b) => alphaCompare(nameOf(a), nameOf(b)) || manualCompare(a, b));
    else if (mode === "due") list.sort(dueCompare);
    else list.sort(manualCompare);
    return list;
  };

  // One group per status key, in the given order, each internally in manual (sort_order) order.
  // Every requested status gets a group even when it ends up empty.
  const groupByStatus = (items, statuses) => {
    const groups = statuses.map((status) => ({ key: status, items: [] }));
    const lookup = {};
    groups.forEach((group) => { lookup[group.key] = group; });
    (Array.isArray(items) ? items : []).forEach((item) => {
      const group = item && lookup[item.status];
      if (group) group.items.push(item);
    });
    groups.forEach((group) => { group.items.sort(manualCompare); });
    return groups;
  };

  // Search --------------------------------------------------------------

  // name/title, one_liner, status_line, leading_metric name + unit, next_step, blocker, owner,
  // notes, and financial_model text (unit_label, year1_notes).
  const searchParts = (item) => {
    if (!item) return [];
    const metric = item.leading_metric || {};
    const model = item.financial_model || {};
    return [
      item.name, item.one_liner, item.status_line,
      metric.name, metric.unit,
      item.next_step, item.blocker, item.owner, item.notes,
      model.unit_label, model.year1_notes,
    ];
  };

  const searchableText = (item) =>
    searchParts(item)
      .filter((part) => part !== null && part !== undefined && part !== "")
      .map(lower)
      .join(" ␟ ");

  const queryWords = (query) => lower(query).trim().split(/\s+/).filter(Boolean);

  // Multiple words: every word must match somewhere in the card's searchable text (AND).
  const matchesQuery = (item, query) => {
    const words = queryWords(query);
    if (!words.length) return true;
    const text = searchableText(item);
    return words.every((word) => text.includes(word));
  };

  const filterHustles = (hustles, query) => {
    const list = Array.isArray(hustles) ? hustles : [];
    const words = queryWords(query);
    if (!words.length) return list.slice();
    return list.filter((item) => matchesQuery(item, query));
  };

  // Drag handles (and keyboard reorder) are only ever on in Status and Your order modes, and
  // never while a search is active.
  const dragEnabled = (mode, searchActive) => !searchActive && (mode === "status" || mode === "manual");

  // View assembly ---------------------------------------------------------
  // Builds exactly what the page should render.
  //   - No search: the main list only ever holds Working/Building/Backlog (Archived is always
  //     behind the bottom toggle). Status mode groups them with headers; the other 3 modes are
  //     one flat, already-sorted list (Backlog included, no headers).
  //   - Active search: pulls in Backlog and Archived matches too. Status mode appends an
  //     Archived group at the end, only when it has matches; the other 3 modes simply sort the
  //     whole matching pool (archived and backlog items appear inline, status badge visible).
  const buildView = (hustles, mode, query) => {
    const all = Array.isArray(hustles) ? hustles : [];
    const searchActive = queryWords(query).length > 0;
    const pool = searchActive ? all.filter((item) => matchesQuery(item, query)) : all.filter(isActive);

    let groups;
    if (mode === "status" || mode === "manual") {
      // Your order reuses the same status-major, sort_order-minor grouping as Status mode
      // (just rendered as one flat list with no headers): sort_order is only ever meaningful
      // within a status group (see hustle.reorder), so a flat view compared on raw sort_order
      // alone would start interleaving Working/Building/Backlog items the moment more than one
      // group had ever been reordered, since every /api/hustles/reorder call renumbers its
      // group back to 1..N.
      groups = groupByStatus(pool, ACTIVE_STATUSES);
      if (searchActive) {
        const archivedMatches = pool.filter((item) => item && item.status === "Archived").sort(manualCompare);
        if (archivedMatches.length) groups = groups.concat([{ key: "Archived", items: archivedMatches }]);
      }
    } else {
      groups = [{ key: null, items: sortByMode(pool, mode) }];
    }

    return {
      mode,
      searchActive,
      groups,
      matches: pool.length,
      total: all.length,
    };
  };

  // Splits an ordered list of hustles into {status: [ids...]} preserving relative order, for
  // persisting a flat "Your order" drag as one /api/hustles/reorder call per status group.
  const idsByStatus = (items) => {
    const result = {};
    (Array.isArray(items) ? items : []).forEach((item) => {
      if (!item) return;
      if (!result[item.status]) result[item.status] = [];
      result[item.status].push(item.id);
    });
    return result;
  };

  return {
    STORAGE_KEY, MODES, DEFAULT_MODE, ACTIVE_STATUSES,
    getMode, setMode,
    alphaCompare, dueCompare, manualCompare,
    isActive, sortByMode, groupByStatus,
    searchableText, matchesQuery, filterHustles,
    dragEnabled, buildView, idsByStatus,
  };
});
