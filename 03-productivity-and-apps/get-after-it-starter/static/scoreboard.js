/* Model scoreboard page. Reads /api/scoreboard (read-only).
   All text goes in through textContent, never as markup.
   Table sorting lives in scoreboard-sort.js (window.SbSort), which must load first. */
(function () {
  "use strict";

  const byId = (id) => document.getElementById(id);
  const SbSort = window.SbSort || null;
  const SESSION = document.querySelector('meta[name="session"]').content;

  const state = {
    data: null,
    query: "",
    sort: "name:asc",
    filters: { provider: new Set(), group: new Set(), tier: new Set(), weights: new Set() },
    open: new Set(),
  };

  // Element helper: h("p", {class: "x"}, "text", childNode). Strings become text nodes.
  const h = (tag, attrs, ...children) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : String(value));
    }
    for (const child of children.flat(Infinity)) {
      if (child === null || child === undefined || child === false) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  };

  const safeUrl = (value) => {
    if (typeof value !== "string") return null;
    try {
      const url = new URL(value);
      return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
    } catch (error) {
      return null;
    }
  };

  const hostOf = (value) => {
    try { return new URL(value).hostname.replace(/^www\./, ""); } catch (error) { return "source"; }
  };

  const sourceLink = (value, label) => {
    const href = safeUrl(value);
    if (!href) return null;
    return h("a", { class: "sb-link", href, target: "_blank", rel: "noopener noreferrer" }, label || hostOf(href));
  };

  const money = (value) => {
    if (typeof value !== "number" || Number.isNaN(value)) return "n/a";
    if (value === 0) return "$0";
    const digits = value >= 1 ? 2 : value >= 0.1 ? 2 : 4;
    return "$" + value.toLocaleString("en-US", { minimumFractionDigits: Math.min(2, digits), maximumFractionDigits: digits });
  };

  const contextLabel = (value) => {
    if (typeof value !== "number" || !value) return "n/a";
    if (value >= 1000000) return (Math.round(value / 10000) / 100).toLocaleString("en-US") + "M";
    if (value >= 1000) return Math.round(value / 1000).toLocaleString("en-US") + "K";
    return String(value);
  };

  const GROUP_LABELS = { frontier: "Frontier", openrouter_popular: "OpenRouter popular", local: "Local" };
  const groupLabel = (value) => GROUP_LABELS[value] || (value ? String(value).replace(/_/g, " ") : "n/a");
  const weightsLabel = (value) => (value === "open" ? "Open weights" : value === "closed" ? "Closed" : value || "n/a");

  // Evidence tags: Known, Likely, Guess. The full tag text stays available as a tooltip.
  const evidenceBadges = (tag) => {
    const text = String(tag || "");
    const found = ["Known", "Likely", "Guess"].filter((word) => new RegExp("\\b" + word + "\\b", "i").test(text));
    if (!found.length) return null;
    return h("span", { class: "sb-tags", title: text },
      found.map((word) => h("span", { class: "sb-tag sb-tag-" + word.toLowerCase() }, word)));
  };

  const ageText = (iso) => {
    const then = new Date(iso).getTime();
    if (Number.isNaN(then)) return null;
    const hours = (Date.now() - then) / 3600000;
    if (hours < 0) return { hours: 0, text: "checked just now" };
    if (hours < 1) return { hours, text: "checked " + Math.max(1, Math.round(hours * 60)) + " minutes ago" };
    if (hours < 48) {
      const n = Math.round(hours);
      return { hours, text: "checked " + n + (n === 1 ? " hour ago" : " hours ago") };
    }
    const days = Math.round(hours / 24);
    return { hours, text: "checked " + days + " days ago" };
  };

  /* Example data banner */
  const renderExampleBanner = () => {
    const box = byId("sb-example");
    if (!box) return;
    if (state.data && state.data.example_data) {
      const note = typeof state.data.example_note === "string" ? state.data.example_note : "";
      box.textContent = note ? "Example data. " + note : "Example data.";
      box.hidden = false;
    } else {
      box.textContent = "";
      box.hidden = true;
    }
  };

  /* Header */
  const renderHeader = () => {
    const d = state.data;
    const version = byId("sb-version");
    if (d.version_label) {
      version.textContent = d.version_label;
      version.hidden = false;
    }
    const parts = [];

    const checkedLabel = d.last_checked_label || d.last_checked;
    const age = d.last_checked_at ? ageText(d.last_checked_at) : null;
    if (checkedLabel) parts.push("Last checked " + checkedLabel);
    else if (d.generated_date) parts.push("Updated " + d.generated_date);
    const counts = d.counts;
    byId("sb-counts").replaceChildren(...[
      [counts.models, "Models"], [counts.providers, "Providers"], [counts.categories, "Categories"]
    ].map(([value, label]) => h("div", {}, h("strong", {}, value), h("span", {}, label))));
    byId("sb-meta").textContent = parts.join(" · ") || "No dates in the scoreboard file.";
    const stale = byId("sb-stale");
    const limit = d.stale_after_hours || 36;
    if (age && age.hours > limit) {
      stale.textContent = "Stale: the last check is more than " + limit + " hours old. Prices and picks may have moved.";
      stale.hidden = false;
    } else if (!d.last_checked_at) {
      stale.textContent = "No last checked time found, so freshness is unknown.";
      stale.hidden = false;
    } else {
      stale.hidden = true;
    }
  };

  /* Section jump links */
  const renderJump = () => {
    const d = state.data;
    const items = [["picks", "Picks"], ["models", "Models"], ["routing", "Routing"], ["changelog", "History"]];
    const select = byId("category-jump");
    select.hidden = !d.categories.length;
    select.append(...d.categories.map(category => h("option", {value: category.key}, category.label)));
    select.addEventListener("change", () => {
      const key = select.value;
      select.value = "";
      if (!key) return;
      if (location.hash === "#" + encodeURIComponent(key)) applyHash();
      else location.hash = key;
    });
    byId("sb-jump").replaceChildren(...items.map(([id, label]) =>
      h("a", { class: "sb-jump-link", href: "#" + id }, label)));
  };

  /* Picks by category */
  const PICKS = [
    ["headline_pick", "Top pick"],
    ["value_pick", "Value"],
    ["open_pick", "Open"],
    ["local_pick", "Local"],
  ];

  const rankedModel = (model) => {
    const price = model.input_per_1m !== null && model.input_per_1m !== undefined
      ? money(model.input_per_1m) + " in, " + money(model.output_per_1m) + " out per 1M"
      : (typeof model.per_1m_chars_usd === "number" ? money(model.per_1m_chars_usd) + " per 1M characters" : "");
    const bits = [];
    if (model.tier) bits.push(model.tier);
    if (price) bits.push(price);
    if (typeof model.typical_job_usd === "number") bits.push("typical job " + money(model.typical_job_usd));
    if (model.perf_per_dollar_rank !== null && model.perf_per_dollar_rank !== undefined) bits.push("value rank " + model.perf_per_dollar_rank);
    const sources = (model.sources || []).map((url) => sourceLink(url)).filter(Boolean);
    return h("li", { class: "sb-ranked" },
      h("div", { class: "sb-ranked-head" },
        h("span", { class: "sb-rank" }, typeof model.pick_rank === "number" ? "#" + model.pick_rank : "·"),
        h("span", { class: "sb-ranked-name" }, model.model || "Unnamed"),
        evidenceBadges(model.tag)),
      typeof model.pick_rank === "string" ? h("p", { class: "sb-ranked-meta" }, "Rank: " + model.pick_rank) : null,
      bits.length ? h("p", { class: "sb-ranked-meta sb-num" }, bits.join(" · ")) : null,
      sources.length ? h("p", { class: "sb-sources" }, "Sources: ", sources.flatMap((link, index) => (index ? [", ", link] : [link]))) : null);
  };

  const categoryGlyph = (key) => {
    const paths = {
      coding: "m7 6-5 6 5 6m10-12 5 6-5 6M14 3l-4 18",
      reasoning: "M9 18h6m-5 3h4M9 15c0-2-4-3-4-7a7 7 0 0 1 14 0c0 4-4 5-4 7M12 14V9m-2-2 2 2 2-2",
      research: "M17 10a7 7 0 1 0-14 0 7 7 0 1 0 14 0zm-2 5 6 6",
      vision: "M2 12Q12-3 22 12 12 27 2 12ZM15 12a3 3 0 1 0-6 0 3 3 0 0 0 6 0",
      voice: "M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4",
      code_review: "M5 12l5 5 10-11",
    };
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("d", paths[key] || "M5 2h10l4 4v16H5zM9 11h6m-6 5h6");
    svg.append(path);
    return svg;
  };

  const renderPicks = () => {
    const categories = state.data.categories || [];

    if (!categories.length) {
      byId("sb-picks").replaceChildren(h("p", { class: "sb-empty-inline" }, "No category picks in the scoreboard file."));
      return;
    }
    const cards = categories.map((category) => {
      const rows = PICKS.filter(([field]) => category[field]).map(([field, label]) =>
        h("div", { class: "sb-pick" + (field === "headline_pick" ? " is-headline" : "") },
          h("dt", {}, label),
          h("dd", {}, category[field])));
      const groups = [];
      let current = null;
      (category.models || []).forEach((model) => {
        const name = model.list || "";
        if (!current || current.name !== name) {
          current = { name, items: [] };
          groups.push(current);
        }
        current.items.push(model);
      });
      const ranked = (category.models || []).length
        ? h("details", { class: "sb-details" },
          h("summary", {}, "Ranked models (" + category.models.length + ")"),
          category.typical_job_assumption ? h("p", { class: "sb-assumption" }, "Typical job: " + category.typical_job_assumption) : null,
          groups.map((group) => [
            group.name ? h("h4", { class: "sb-list-title" }, group.name) : null,
            h("ol", { class: "sb-ranked-list" }, group.items.map(rankedModel)),
          ]))
        : null;
      return h("article", { class: "sb-card", id: category.key, tabindex: "-1" },
        h("div", { class: "sb-card-head" }, h("h3", {}, categoryGlyph(category.key), category.label), evidenceBadges(category.tag)),
        rows.length ? h("dl", { class: "sb-picks" }, rows) : h("p", { class: "sb-hint" }, "No picks listed."),
        ranked);
    });
    byId("sb-picks").replaceChildren(...cards);
  };

  /* All models */
  // Column definitions. type drives the comparison, kind drives the first click direction
  // (see scoreboard-sort.js), tip is the header tooltip and aria-label text.
  const BASE_COLUMNS = [
    { key: "name", label: "Model", type: "string", kind: "text",
      tip: "Model name. Click a row to open its details." },
    { key: "provider", label: "Provider", type: "string", kind: "text",
      tip: "The company that makes the model." },
    { key: "tier", label: "Tier", type: "number", kind: "rank",
      tip: "Class within the model family, from the provider's own positioning. See the legend." },
    { key: "input", label: "Input $/1M", type: "number", kind: "price",
      tip: "US dollars per 1 million input tokens. Lower is cheaper." },
    { key: "output", label: "Output $/1M", type: "number", kind: "price",
      tip: "US dollars per 1 million output tokens. Lower is cheaper." },
    { key: "context", label: "Context", type: "number", kind: "context",
      tip: "Context window: how many tokens the model can read in one request. Bigger holds more." },
  ];
  const TAIL_COLUMNS = [
    { key: "source", label: "Price source", type: "string", kind: "text",
      tip: "Where the price comes from. Sorts by site name." },
  ];
  const RESERVED_KEYS = new Set(BASE_COLUMNS.concat(TAIL_COLUMNS).map((col) => col.key).concat(["group", "bench"]));
  let columns = BASE_COLUMNS.concat(TAIL_COLUMNS);

  const tierClasses = () => ((state.data && Array.isArray(state.data.tier_classes)) ? state.data.tier_classes : [])
    .filter((item) => item && typeof item.id === "string" && item.id);

  // One column per benchmark_columns entry, between Context and Price source.
  const buildColumns = (payload) => {
    const seen = new Set();
    const bench = (Array.isArray(payload.benchmark_columns) ? payload.benchmark_columns : [])
      .filter((col) => {
        if (!col || typeof col.key !== "string" || !col.key || RESERVED_KEYS.has(col.key) || seen.has(col.key)) return false;
        seen.add(col.key);
        return true;
      })
      .map((col) => ({
        key: col.key,
        label: col.label || col.title || col.key,
        type: "number",
        kind: "bench",
        tip: col.measures || col.title || col.label || col.key,
        bench: col,
      }));
    const classes = tierClasses();
    const tierText = classes.length
      ? { ascText: (classes[0].label || classes[0].id) + " first",
          descText: (classes[classes.length - 1].label || classes[classes.length - 1].id) + " first" }
      : {};
    columns = BASE_COLUMNS.map((col) => (col.key === "tier" ? Object.assign({}, col, tierText) : col))
      .concat(bench, TAIL_COLUMNS);
  };

  const tierId = (model) => {
    const value = model.tier_class;
    if (value && typeof value === "object") return typeof value.id === "string" && value.id ? value.id : null;
    return typeof value === "string" && value ? value : null;
  };

  const tierInfo = (model) => {
    const id = tierId(model);
    if (!id) return null;
    const raw = model.tier_class && typeof model.tier_class === "object" ? model.tier_class : {};
    const known = tierClasses().find((item) => item.id === id) || {};
    return {
      id,
      label: String(raw.label || known.label || id.replace(/_/g, " ")),
      tag: raw.tag || model.tier_class_tag || null,
      source: raw.source || model.tier_class_source || null,
      basis: raw.basis || model.tier_class_basis || "",
    };
  };

  const tierRank = (model) => {
    const id = tierId(model);
    if (!id) return null;
    const classes = tierClasses();
    const index = classes.findIndex((item) => item.id === id);
    return index >= 0 ? index : classes.length;
  };

  const safeClassId = (id) => (typeof id === "string" && /^[a-z0-9_-]+$/i.test(id) ? id.toLowerCase() : "other");

  const tierPill = (info) => (info
    ? h("span", { class: "sb-tier sb-tier-" + safeClassId(info.id), title: info.basis || info.label }, info.label)
    : h("span", { class: "sb-tier sb-tier-none sb-na sb-hint", title: "No tier class in the scoreboard file yet." }, "Unclassified"));

  const benchEntry = (model, key) => {
    const entry = model.bench && typeof model.bench === "object" ? model.bench[key] : null;
    return entry && typeof entry === "object" ? entry : null;
  };

  const benchValue = (model, key) => {
    const entry = benchEntry(model, key);
    if (!entry) return null;
    const number = SbSort.toNumber(entry.value);
    return Number.isFinite(number) ? number : null;
  };

  // Uses the column's decimals and unit: Elo has 0 decimals, Terminal-Bench shows a % sign.
  const benchText = (value, col) => {
    if (typeof value !== "number" || !Number.isFinite(value)) return "n/a";
    const info = col || {};
    const decimals = Number.isInteger(info.decimals) && info.decimals >= 0 && info.decimals <= 4 ? info.decimals : 1;
    const text = value.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
    const unit = typeof info.unit === "string" ? info.unit : "";
    if (!unit) return text;
    return unit === "%" ? text + unit : text + " " + unit;
  };

  const na = () => h("span", { class: "sb-na sb-hint" }, "n/a");
  const numCell = (text) => (text === "n/a" ? na() : h("span", { class: "sb-num" }, text));

  // A registry may publish only picks. Omit columns with no data in any row.
  // A benchmark column shows only if at least one model has a value for it.
  const available = new Set(["name", "provider"]);
  const visibleColumns = () => columns.filter((col) => available.has(col.key));

  const findColumns = models => {
    for (const model of models) {
      if (tierId(model)) available.add("tier");
      if (model.input_per_1m != null) available.add("input");
      if (model.output_per_1m != null) available.add("output");
      if (model.context_window) available.add("context");
      for (const col of columns) {
        if (col.kind === "bench" && benchValue(model, col.key) !== null) available.add(col.key);
      }
      if (model.price_source) available.add("source");
    }
    buildSortSelect();
  };

  // The Sort-by select mirrors the column definitions: two options per visible column.
  const buildSortSelect = () => {
    const select = byId("sb-sort");
    const options = SbSort.sortOptions(visibleColumns());
    select.replaceChildren(...options.map((option) => h("option", { value: option.value }, option.label)));
    if (!options.some((option) => option.value === state.sort)) state.sort = options.length ? options[0].value : "name:asc";
    select.value = state.sort;
  };

  const currentSort = () => SbSort.parseSort(state.sort) || { key: "name", dir: "asc" };

  const sortValue = (model, key) => {
    switch (key) {
      case "name": return model.name || model.key || "";
      case "provider": return model.provider || null;
      case "tier": return tierRank(model);
      case "input": return model.input_per_1m;
      case "output": return model.output_per_1m;
      case "context": return model.context_window || null;
      case "source": {
        const href = safeUrl(model.price_source);
        return href ? hostOf(href) : null;
      }
      default: return benchValue(model, key);
    }
  };

  const visibleModels = () => {
    const d = state.data;
    const f = state.filters;
    const words = state.query.toLowerCase().split(/\s+/).filter(Boolean);
    const shown = (d.models || []).filter((model) => {
      if (f.provider.size && !f.provider.has(model.provider)) return false;
      if (f.group.size && !f.group.has(model.group)) return false;
      if (f.tier.size && !f.tier.has(tierId(model))) return false;
      if (f.weights.size && !f.weights.has(model.weights)) return false;
      const tier = tierInfo(model);
      const hay = (model.search || (model.name || "").toLowerCase()) + (tier ? " " + tier.label.toLowerCase() : "");
      return words.every((word) => hay.includes(word));
    });
    // Missing values always sort last; ties break by name (see scoreboard-sort.js).
    return SbSort.sortRows(shown, currentSort(), sortValue, columns);
  };

  const filterCount = () => {
    const f = state.filters;
    return f.provider.size + f.group.size + f.tier.size + f.weights.size;
  };

  const chip = (label, pressed, onToggle, group) =>
    h("button", { type: "button", class: "sb-chip", "data-filter": group || null, "aria-pressed": pressed ? "true" : "false", onclick: onToggle }, label);

  const chipKey = (node) => (node.getAttribute("data-filter") || "") + "\n" + node.textContent;

  const toggleIn = (set, value) => {
    if (set.has(value)) set.delete(value);
    else set.add(value);
    renderFilters();
    renderModels();
  };

  const renderFilters = () => {
    const models = state.data.models || [];
    const f = state.filters;
    const uniq = (field) => Array.from(new Set(models.map((model) => model[field]).filter(Boolean)));
    const providers = uniq("provider").sort((a, b) => a.localeCompare(b));
    const groups = uniq("group");
    const weights = uniq("weights");
    const present = new Set(models.map(tierId).filter(Boolean));
    const tiers = tierClasses().filter((item) => present.has(item.id));
    const row = (label, chips) => (chips.length
      ? h("div", { class: "sb-filter-row", role: "group", "aria-label": label }, h("span", { class: "sb-filter-label" }, label), h("div", { class: "sb-chips" }, chips))
      : null);
    const rows = [
      row("Provider", providers.map((name) => chip(name, f.provider.has(name), () => toggleIn(f.provider, name), "provider"))),
      groups.length > 1 && row("Group", groups.map((name) => chip(groupLabel(name), f.group.has(name), () => toggleIn(f.group, name), "group"))),
      tiers.length > 0 && row("Tier", tiers.map((item) => chip(item.label || item.id, f.tier.has(item.id), () => toggleIn(f.tier, item.id), "tier"))),
      weights.length > 1 && row("Weights", weights.map((name) => chip(weightsLabel(name), f.weights.has(name), () => toggleIn(f.weights, name), "weights"))),
    ].filter(Boolean);
    const count = filterCount();
    byId("sb-applied").textContent = count ? " (" + count + ")" : "";
    byId("sb-reset").hidden = !count && !state.query;
    byId("sb-toggle").hidden = !rows.length;
    byId("sb-scroll").scrollTop = 0;
    // Chips are rebuilt on every change, so hand keyboard focus back to the one that was pressed.
    const box = byId("sb-filters");
    const active = document.activeElement;
    const focused = active && box.contains(active) && active.classList.contains("sb-chip") ? chipKey(active) : null;
    box.replaceChildren(...rows);
    if (focused !== null) {
      const again = Array.from(box.querySelectorAll(".sb-chip")).find((node) => chipKey(node) === focused);
      if (again) again.focus();
    }
  };

  const clearAll = () => {
    const f = state.filters;
    f.provider.clear();
    f.group.clear();
    f.tier.clear();
    f.weights.clear();
    state.query = "";
    byId("sb-search").value = "";
    renderFilters();
    renderModels();
  };

  /* Tier legend and benchmark guide (inside #sb-legend, between the filters and the table) */
  const renderLegend = () => {
    const box = byId("sb-legend");
    if (!box) return;
    const classes = tierClasses();
    const bench = columns.filter((col) => col.kind === "bench");
    if (!classes.length && !bench.length) {
      box.replaceChildren();
      box.hidden = true;
      return;
    }
    const models = state.data.models || [];
    const parts = [];
    if (classes.length) {
      parts.push(
        h("h3", { class: "sb-guide-title" }, "Tier legend"),
        h("ul", { class: "sb-legend-list" }, classes.map((item) =>
          h("li", { class: "sb-legend-item" }, tierPill({ id: item.id, label: item.label || item.id, basis: item.blurb }), " ", item.blurb || ""))),
        h("p", { class: "sb-hint" }, "Known = the provider's docs name this model; Likely = inferred from the family or a newer sibling."));
    }
    if (bench.length) {
      parts.push(h("h3", { class: "sb-guide-title" }, "Benchmark guide"));
      if (state.data.bench_date) {
        parts.push(h("p", { class: "sb-hint" }, "Scores as of " + state.data.bench_date + " unless a model's details say otherwise."));
      }
      parts.push(h("dl", { class: "sb-facts sb-legend-bench" }, bench.map((col) => {
        const info = col.bench;
        const counted = models.filter((model) => benchValue(model, col.key) !== null).length;
        const covered = Number.isInteger(info.coverage) ? info.coverage : counted;
        const total = Number.isInteger(info.models) ? info.models : models.length;
        const link = sourceLink(info.source);
        return h("div", { class: "sb-guide-bench" },
          h("dt", {}, col.label),
          h("dd", {},
            info.title && info.title !== col.label ? h("strong", {}, info.title) : null,
            info.measures ? h("p", {}, info.measures) : null,
            info.why ? h("p", {}, "Why chosen: " + info.why) : null,
            h("p", { class: "sb-hint" }, "Coverage: " + covered + " of " + total + " models", link ? [" · Source: ", link] : null)));
      })));
    }
    box.replaceChildren(h("details", { class: "sb-guide" },
      h("summary", {}, "Tier legend and benchmark guide"), parts));
    box.hidden = false;
  };

  const setSort = (value) => {
    const parsed = SbSort.parseSort(value);
    if (!parsed || !available.has(parsed.key)) return;
    state.sort = parsed.key + ":" + parsed.dir;
    const select = byId("sb-sort");
    if (select.value !== state.sort) select.value = state.sort;
    renderHead();
    renderModels();

    const wrap = byId("sb-scroll");
    wrap.scrollTop = 0;

    if (parsed.key === "name") wrap.scrollLeft = 0;
    else revealColumn(byId("sb-thead").querySelector("th[aria-sort]"));
  };

  // Keep the selected column clear of the pinned Model column.
  const revealColumn = (cell) => {
    if (!cell || cell.cellIndex < 1 || cell.colSpan > 1) return;

    const wrap = byId("sb-scroll");
    const pinned = byId("sb-thead").querySelector(".sb-col-name");
    if (!pinned || !wrap.clientWidth) return;

    const left = pinned.getBoundingClientRect().right;
    const right = wrap.getBoundingClientRect().left
      + wrap.clientLeft + wrap.clientWidth;
    const rect = cell.getBoundingClientRect();

    if (rect.left < left || rect.width > right - left) {
      wrap.scrollLeft += rect.left - left;
    } else if (rect.right > right) {
      wrap.scrollLeft += rect.right - right;
    }
  };

  byId("sb-table").addEventListener("focusin", (event) => {
    revealColumn(event.target.closest("th, td"));
  });

  const cellClass = (col) => "sb-col-" + col.key
    + (col.key === "tier" ? " sb-col-group" : "")
    + (col.kind === "bench" ? " sb-col-bench" : "")
    + (["price", "context", "bench"].includes(col.kind) ? " sb-num-col" : "");

  const renderHead = () => {
    const { key, dir } = currentSort();
    const cells = visibleColumns().map((col) => {
      const active = key === col.key;
      const next = SbSort.nextSort({ key, dir }, col.key, columns);
      const arrow = active ? (dir === "desc" ? "\u2193" : "\u2191") : "\u2195";
      return h("th", { scope: "col", class: cellClass(col), "data-col": col.key,
        "aria-sort": active ? (dir === "desc" ? "descending" : "ascending") : null },
        h("button", { type: "button", class: "sb-sort-button" + (active ? " is-active" : ""),
          title: col.tip, "aria-label": col.label + ". Sort " +
            (next.dir === "desc" ? "descending" : "ascending") + ". " + col.tip,
          onclick: () => setSort(next.key + ":" + next.dir) },
          h("span", { class: "sb-sort-label" }, col.label),
          h("span", { class: "sb-sort-arrow" + (active ? "" : " is-idle"), "aria-hidden": "true" }, arrow)));
    });
    const head = byId("sb-thead");
    const active = document.activeElement;
    const th = active && head.contains(active) ? active.closest("th") : null;
    const focused = th ? th.getAttribute("data-col") : null;
    head.replaceChildren(h("tr", {}, cells));
    if (focused) {
      const again = Array.from(head.querySelectorAll("th")).find((node) => node.getAttribute("data-col") === focused);
      const button = again && again.querySelector("button");
      if (button) button.focus();
    }
  };

  // Per-model source and date fall back to the column source and the top level bench_date.
  const sourceAndDate = (url, date) => {
    const bits = [];
    const link = sourceLink(url);
    if (link) bits.push(" · ", link);
    if (date) bits.push(" · " + date);
    return bits;
  };

  const benchList = (model) => {
    const fallbackDate = state.data.bench_date || null;
    const items = columns.filter((col) => col.kind === "bench").map((col) => {
      const value = benchValue(model, col.key);
      if (value === null) return null;
      const entry = benchEntry(model, col.key) || {};
      return h("li", {},
        h("strong", {}, col.label + ": "),
        h("span", { class: "sb-num" }, benchText(value, col.bench)),
        entry.note ? " (" + entry.note + ")" : null,
        sourceAndDate(entry.source || col.bench.source, entry.date || fallbackDate));
    }).filter(Boolean);
    const pro = model.swe_bench_pro;
    if (pro && typeof pro === "object") {
      const number = SbSort.toNumber(pro.value);
      if (Number.isFinite(number)) {
        const badges = evidenceBadges(pro.tag);
        items.push(h("li", {},
          h("strong", {}, "SWE-bench Pro: "),
          h("span", { class: "sb-num" }, benchText(number, { decimals: 1, unit: "%" })),
          pro.who_ran ? " (" + pro.who_ran + ")" : null,
          badges ? [" ", badges] : null,
          sourceAndDate(pro.source, pro.date || fallbackDate)));
      }
    }
    return items.length ? [h("h4", { class: "sb-list-title" }, "Benchmarks"), h("ul", { class: "sb-bench-list" }, items)] : null;
  };

  const detailRow = (model) => {
    const facts = [];
    if (model.best_use) facts.push(["Best use", model.best_use]);
    const tier = tierInfo(model);
    if (tier) {
      const badges = evidenceBadges(tier.tag);
      const link = sourceLink(tier.source);
      facts.push(["Tier", [tierPill(tier), tier.basis ? " " + tier.basis : null, badges ? [" ", badges] : null, link ? [" ", link] : null]]);
    }
    if (model.license) facts.push(["License", model.license]);
    if (model.weights) facts.push(["Weights", weightsLabel(model.weights)]);
    (model.benchmarks || []).forEach((bench) => facts.push([bench.label, String(bench.value)]));
    if (model.benchmark_date) facts.push(["Benchmarks as of", model.benchmark_date]);
    const links = [];
    const price = sourceLink(model.price_source, "Price source (" + hostOf(model.price_source) + ")");
    if (price) links.push(price);
    (model.sources || []).forEach((url) => {
      const link = sourceLink(url, "Benchmarks (" + hostOf(url) + ")");
      if (link) links.push(link);
    });
    return h("tr", { class: "sb-detail", id: "detail-" + encodeURIComponent(model.key) },
      h("td", { colspan: String(visibleColumns().length) },
        model.description ? h("p", { class: "sb-description" }, model.description) : null,
        facts.length ? h("dl", { class: "sb-facts sb-num" }, facts.map(([label, value]) => h("div", {}, h("dt", {}, label), h("dd", {}, value)))) : null,
        benchList(model),
        links.length ? h("p", { class: "sb-sources" }, "Sources: ", links.flatMap((link, index) => (index ? [", ", link] : [link]))) : null));
  };

  const toggleModel = (key, force) => {
    const open = force === undefined ? !state.open.has(key) : force;
    if (open) state.open.add(key);
    else state.open.delete(key);
    renderModels();
    const row = byId("model-" + encodeURIComponent(key));
    const button = row && row.querySelector(".sb-model-button");
    if (button) button.focus({ preventScroll: true });
  };

  const cellContent = (model, col) => {
    if (col.kind === "bench") {
      const value = benchValue(model, col.key);
      if (value === null) return na();
      const entry = benchEntry(model, col.key) || {};
      return h("span", { class: "sb-num", title: entry.note || null }, benchText(value, col.bench));
    }
    switch (col.key) {
      case "provider": return model.provider || na();
      case "tier": return tierPill(tierInfo(model));
      case "input": return numCell(money(model.input_per_1m));
      case "output": return numCell(money(model.output_per_1m));
      case "context": return numCell(contextLabel(model.context_window));
      case "source": return sourceLink(model.price_source) || na();
      default: return na();
    }
  };

  const modelRow = (model) => {
    const open = state.open.has(model.key);
    const cells = visibleColumns().map((col) => (col.key === "name"
      ? h("th", { scope: "row", class: "sb-col-name" },
        h("button", { type: "button", class: "sb-model-button", "aria-expanded": open ? "true" : "false", "aria-controls": open ? "detail-" + encodeURIComponent(model.key) : null },
          h("span", { class: "sb-caret", "aria-hidden": "true" }, "›"),
          h("span", { class: "sb-model-name" }, model.name || model.key)),
        h("span", { class: "sb-model-badges" }, evidenceBadges(model.tag)))
      : h("td", { class: cellClass(col), "data-label": col.label }, cellContent(model, col))));
    const row = h("tr", { class: "sb-row" + (open ? " is-open" : ""), "data-key": model.key, id: "model-" + encodeURIComponent(model.key) }, cells);
    row.addEventListener("click", (event) => {
      if (event.target.closest("a")) return;
      toggleModel(model.key);
    });
    return open ? [row, detailRow(model)] : [row];
  };

  const renderModels = () => {
    const all = state.data.models || [];
    const shown = visibleModels();
    byId("models-count").textContent = shown.length === all.length
      ? all.length + " models"
      : shown.length + " of " + all.length + " models";
    byId("sb-tbody").replaceChildren(...shown.flatMap(modelRow));
    byId("sb-no-models").hidden = shown.length > 0 || !all.length;
    byId("sb-table").hidden = shown.length === 0;
    byId("sb-scroll").hidden = byId("sb-table-options").hidden = !shown.length;
    if (!all.length) {
      byId("models-count").textContent = "No models in the scoreboard file.";
    }
  };

  /* Routing table */
  const renderRouting = () => {
    const rows = state.data.routing || [];
    const rule = state.data.ranking_rule || {};
    const order = Array.isArray(rule.order) ? rule.order.join(", then ") : "";
    byId("routing-hint").textContent = order ? "Ranked by " + order + "." : "";
    if (!rows.length) {
      byId("sb-routing").replaceChildren(h("p", { class: "sb-empty-inline" }, "No routing rows in the scoreboard file."));
      return;
    }
    byId("sb-routing").replaceChildren(...rows.map((row) => {
      const facts = [
        ["Primary", row.primary_model],
        ["Fallback", row.fallback],
        ["Local option", row.local_option]
      ].filter(([, value]) => value);

      return h("article", { class: "sb-route" },
        h("div", { class: "sb-card-head" },
          h("h3", {}, row.task_type || "Task"),
          evidenceBadges(row.tag)),
        h("dl", { class: "sb-facts" }, facts.map(([label, value]) =>
          h("div", { class: label === "Primary" ? "is-primary" : "" },
            h("dt", {}, label),
            h("dd", {}, value)))),
        row.why ? h("details", { class: "sb-details" },
          h("summary", {}, "Why this pick",
            h("span", { class: "sr-only" },
              " for " + (row.task_type || "this task"))),
          h("p", {}, row.why)) : null);
    }));
  };

  /* Changelog */
  const renderChangelog = () => {
    const entries = state.data.changelog || [];
    const total = (state.data.counts || {}).changelog_total || entries.length;
    byId("changelog-hint").textContent = entries.length ? "Latest " + entries.length + " of " + total + " entries" : "";
    if (!entries.length) {
      byId("sb-changelog").replaceChildren(h("li", { class: "sb-empty-inline" }, "No changelog entries."));
      return;
    }
    byId("sb-changelog").replaceChildren(...entries.map((entry, index) =>
      h("li", { class: "sb-change" },
        h("details", { open: index === 0 },
          h("summary", { class: "sb-change-head sb-num" },
            h("strong", {}, entry.date || "Undated"),
            entry.time_et ? " " + entry.time_et : "",
            entry.version ? h("span", { class: "sb-version" }, entry.version) : null),
          h("ul", {}, (entry.changes || []).map((text) => h("li", {}, text)))))));
  };

  /* Deep links: #coding, #models, #model=<key>, ?q=text */
  const applyHash = () => {
    let hash = "";
    try { hash = decodeURIComponent(window.location.hash.replace(/^#/, "")); } catch (error) { hash = ""; }
    if (!hash) return;
    if (hash.startsWith("model=")) {
      const key = hash.slice(6);
      const model = (state.data.models || []).find((item) => item.key === key);
      if (!model) return;
      // Make sure the row is not filtered away, then open it.
      if (!visibleModels().some((item) => item.key === key)) clearAll();
      state.open.add(key);
      renderModels();
      const row = byId("model-" + encodeURIComponent(key));
      if (row) row.scrollIntoView({ block: "start" });
      return;
    }
    const target = byId(hash);
    if (!target || !byId("sb-content").contains(target)) return;
    target.scrollIntoView({ block: "start" });
    if (target.classList.contains("sb-card")) {
      document.querySelectorAll(".sb-card.is-target").forEach((node) => node.classList.remove("is-target"));
      target.classList.add("is-target");
      target.focus({ preventScroll: true });
    }
  };

  const applyQuery = () => {
    const q = new URLSearchParams(window.location.search).get("q");
    if (!q) return false;
    state.query = q.slice(0, 120);
    byId("sb-search").value = state.query;
    return true;
  };

  const showError = (title, text) => {
    byId("sb-content").hidden = true;
    byId("sb-meta").textContent = "";
    byId("sb-error-title").textContent = title;
    byId("sb-error-text").textContent = text;
    byId("sb-error").hidden = false;
  };

  const renderAll = () => {
    byId("sb-error").hidden = true;
    byId("sb-content").hidden = false;
    renderExampleBanner();
    renderHeader();
    renderJump();
    byId("sb-jump").prepend(h("a", {
      class: "sb-jump-link", href: "#sb-root", "aria-label": "Top of scoreboard"
    }, "Top"));
    renderPicks();
    renderFilters();
    renderLegend();
    renderHead();
    renderModels();
    renderRouting();
    renderChangelog();
  };

  const load = async () => {
    if (!SbSort) {
      showError("Scoreboard unavailable", "The table sort helper (scoreboard-sort.js) did not load. Reload the page.");
      return;
    }
    let response;
    try {
      response = await fetch("/api/scoreboard", { headers: { Accept: "application/json", "X-Session": SESSION } });
    } catch (error) {
      showError("Can't reach the list", "Check that The Get After It List is running, then reload.");
      return;
    }
    let payload = null;
    try { payload = await response.json(); } catch (error) { payload = null; }
    if (response.status === 404) {
      showError("No scoreboard yet", (payload && payload.message) || "No scoreboard data found.");
      return;
    }
    if (!response.ok || !payload) {
      showError("Scoreboard unavailable", (payload && payload.message) || "Scoreboard data is unreadable.");
      return;
    }
    state.data = payload;
    buildColumns(payload);
    findColumns(payload.models || []);
    const hadQuery = applyQuery();
    renderAll();
    if (window.location.hash) applyHash();
    else if (hadQuery) byId("models").scrollIntoView({ block: "start" });
  };

  byId("sb-search").addEventListener("input", (event) => {
    state.query = event.target.value;
    if (state.data) {
      renderFilters();
      renderModels();
    }
  });
  byId("sb-sort").addEventListener("change", (event) => { if (state.data) setSort(event.target.value); });
  byId("sb-toggle").addEventListener("click", (event) => {
    const box = byId("sb-filters");
    box.hidden = !box.hidden;
    event.currentTarget.setAttribute("aria-expanded", String(!box.hidden));
  });

  const resetSearch = () => {
    if (!state.data) return;
    clearAll();
    byId("sb-search").focus();
  };

  byId("sb-reset").addEventListener("click", resetSearch);
  byId("sb-clear").addEventListener("click", resetSearch);
  window.addEventListener("hashchange", () => { if (state.data) applyHash(); });

  load();
})();
