"use strict";

// 4 lifecycle statuses, status-group-major order. Archived is never in the main list (except
// during a search); it is reached only through the "Archived (N)" link at the bottom of the page.
const STATUSES = ["Working", "Building", "Backlog", "Archived"];
const BACKLOG_OPEN_KEY = "gai-hustle-backlog-open";
const ONE_LINER_MAX = 240;
const UNIT_LABEL_MAX = 120;
const YEAR1_NOTES_MAX = 2000;
const LEADING_METRIC_UNIT_MAX = 120;
const state = {
  data: null,
  editing: null,
  renaming: null,
  dragging: false,
  queued: false,
  refreshTimer: null,
  archivedOpen: false,
  sortMode: HustleSort.DEFAULT_MODE,
  query: "",
};

function safeStorage() {
  try {
    return window.localStorage;
  } catch (_error) {
    return null;
  }
}

state.sortMode = HustleSort.getMode(safeStorage());

function getBacklogOpen() {
  try {
    return localStorage.getItem(BACKLOG_OPEN_KEY) === "1";
  } catch (_error) {
    return false;
  }
}

function setBacklogOpen(value) {
  try {
    localStorage.setItem(BACKLOG_OPEN_KEY, value ? "1" : "0");
  } catch (_error) {
    // localStorage unavailable (e.g. private mode): the choice just won't persist.
  }
}

function byId(id) {
  return document.getElementById(id);
}

async function request(path, options = {}) {
  const settings = {
    method: options.method || "GET",
    headers: {},
  };
  if (options.body !== undefined) {
    settings.headers["Content-Type"] = "application/json";
    settings.headers["X-GAIL"] = "1";
    settings.body = JSON.stringify(options.body);
  }
  let response;
  try {
    response = await fetch(path, settings);
  } catch (_error) {
    throw new Error("Can't reach the list.");
  }
  let payload;
  try {
    payload = await response.json();
  } catch (_error) {
    throw new Error("Can't reach the list.");
  }
  if (!response.ok) {
    const error = new Error(payload.message || "Request failed.");
    error.status = response.status;
    error.payload = payload;
    throw error;
  }
  return payload;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function isUnknown(value) {
  return value === null || value === undefined || value === "";
}

const SVG_NS = "http://www.w3.org/2000/svg";

function isNumericValue(value) {
  return typeof value === "number" && Number.isFinite(value);
}

function metricText(value) {
  if (isUnknown(value)) return "unknown";
  if (isNumericValue(value)) return value.toLocaleString("en-US");
  return String(value);
}

function money(value) {
  if (isUnknown(value)) return "unknown";
  const number = Number(value);
  return number.toLocaleString("en-US", {style:"currency", currency:"USD", minimumFractionDigits: Number.isInteger(number) ? 0 : 2});
}

function dateLabel(value) {
  if (!value) return "";
  const parsed = new Date(`${value}T12:00:00`);
  return parsed.toLocaleDateString("en-US", {month: "short", day: "numeric"});
}

function relativeUpdated(item) {
  if (item.age_days === 0) return "Updated today";
  return `Updated ${item.age_days}d ago`;
}

function announce(message) {
  byId("sr-live").textContent = "";
  window.setTimeout(() => { byId("sr-live").textContent = message; }, 10);
}

function setMessage(message) {
  byId("form-message").textContent = message || "";
}

function field(label, type, value, name, options = {}) {
  const wrapper = document.createElement("div");
  wrapper.className = `hustle-field${options.wide ? " hustle-field-wide" : ""}`;
  const labelNode = document.createElement("label");
  labelNode.textContent = label;
  labelNode.htmlFor = `${name}-${options.id}`;
  const input = document.createElement(type === "select" ? "select" : type === "textarea" ? "textarea" : "input");
  input.id = labelNode.htmlFor;
  input.name = name;
  if (type !== "select" && type !== "textarea") input.type = type;
  if (options.placeholder) input.placeholder = options.placeholder;
  if (options.maxLength) input.maxLength = options.maxLength;
  if (type === "select") {
    (options.choices || STATUSES).forEach((choice) => {
      const option = document.createElement("option");
      option.value = choice;
      option.textContent = choice;
      option.selected = choice === value;
      input.append(option);
    });
  } else {
    input.value = isUnknown(value) ? "" : value;
  }
  wrapper.append(labelNode, input);
  return {wrapper, input};
}

function saveField(item, name, input) {
  let value = input.value;
  const isCash = name === "cash_in" || name === "cash_out";
  if (isCash) value = value.trim() === "" ? null : Number(value);
  if (name === "next_step_due" && value === "") value = null;
  // Only write when something changed, so tabbing through a card never bumps "last updated".
  const current = isCash
    ? (isUnknown(item[name]) ? null : Number(item[name]))
    : (item[name] ?? (name === "next_step_due" ? null : ""));
  const next = typeof value === "string" ? value.trim() : value;
  if (next === current || (typeof current === "string" && next === current.trim())) return Promise.resolve();
  return request(`/api/hustles/${item.id}`, {method: "POST", body: {[name]: value}})
    .then((payload) => {
      replaceItem(payload.hustle);
      setMessage("");
    })
    .catch((error) => {
      setMessage(error.message);
      input.value = item[name] ?? "";
    });
}

function saveNestedField(item, group, name, input) {
  // financial_model and leading_metric are partial-merge objects: send only the one sub-field
  // that changed, as the server stores (and the rest of the stored object is left alone).
  const raw = typeof input.value === "string" ? input.value.trim() : input.value;
  const value = raw === "" ? null : raw;
  const stored = item[group] && item[group][name] != null ? item[group][name] : null;
  const storedText = stored === null ? "" : String(stored);
  if (raw === storedText) return Promise.resolve();
  return request(`/api/hustles/${item.id}`, {method: "POST", body: {[group]: {[name]: value}}})
    .then((payload) => {
      replaceItem(payload.hustle);
      setMessage("");
    })
    .catch((error) => {
      setMessage(error.message);
      input.value = storedText;
    });
}

function nestedField(label, value, group, name, options = {}) {
  const wrapper = document.createElement("div");
  wrapper.className = `hustle-field${options.wide ? " hustle-field-wide" : ""}`;
  const labelNode = document.createElement("label");
  labelNode.textContent = label;
  const inputId = `${group}-${name}-${options.id}`;
  labelNode.htmlFor = inputId;
  const input = document.createElement("input");
  input.id = inputId;
  input.type = options.numeric ? "number" : "text";
  if (options.numeric) {
    if (!options.allowNegative) input.min = "0";
    input.step = options.step || "0.01";
  }
  if (options.maxLength) input.maxLength = options.maxLength;
  if (options.placeholder) input.placeholder = options.placeholder;
  input.value = isUnknown(value) ? "" : value;
  wrapper.append(labelNode, input);
  return {wrapper, input};
}

function metricUnitAddsInfo(name, unit) {
  if (isUnknown(unit)) return false;
  const nameWords = new Set(String(name || "").toLowerCase().match(/[a-z0-9]+/g) || []);
  const unitWords = String(unit).toLowerCase().match(/[a-z0-9]+/g) || [];
  if (!unitWords.length) return false;
  return !unitWords.every((word) => nameWords.has(word));
}

function renderLeadingMetric(item) {
  const metric = item.leading_metric;
  if (!metric) return null;
  if (isUnknown(metric.name) && isUnknown(metric.current) && isUnknown(metric.year1_target)) return null;

  const showUnit = metricUnitAddsInfo(metric.name, metric.unit);

  const wrap = document.createElement("div");
  wrap.className = "kpi-strip";

  const name = document.createElement("span");
  name.className = "kpi-name";
  name.textContent = metric.name || "One number";
  wrap.append(name);

  const current = document.createElement("span");
  current.className = "kpi-current";
  current.textContent = metricText(metric.current);
  wrap.append(current);

  const arrow = document.createElement("span");
  arrow.className = "kpi-arrow";
  arrow.setAttribute("aria-hidden", "true");
  arrow.textContent = "→";
  wrap.append(arrow);

  const target = document.createElement("span");
  target.className = "kpi-target";
  const targetText = isUnknown(metric.year1_target) ? "Target unknown" : `Target ${metricText(metric.year1_target)}`;
  target.textContent = showUnit ? `${targetText} ${metric.unit}` : targetText;
  wrap.append(target);

  if (isNumericValue(metric.current) && isNumericValue(metric.year1_target) && metric.year1_target > 0) {
    const pct = Math.max(0, Math.min(1, metric.current / metric.year1_target));
    const bar = document.createElementNS(SVG_NS, "svg");
    bar.setAttribute("viewBox", "0 0 100 6");
    bar.setAttribute("preserveAspectRatio", "none");
    bar.setAttribute("class", "kpi-bar");
    bar.setAttribute("role", "img");
    bar.setAttribute(
      "aria-label",
      `${metric.name || "Progress"}: ${metricText(metric.current)} of ${metricText(metric.year1_target)}${showUnit ? " " + metric.unit : ""}, ${Math.round(pct * 100)} percent.`
    );
    const track = document.createElementNS(SVG_NS, "rect");
    track.setAttribute("x", "0");
    track.setAttribute("y", "0");
    track.setAttribute("width", "100");
    track.setAttribute("height", "6");
    track.setAttribute("rx", "3");
    track.setAttribute("class", "kpi-bar-track");
    bar.append(track);
    const fill = document.createElementNS(SVG_NS, "rect");
    fill.setAttribute("x", "0");
    fill.setAttribute("y", "0");
    fill.setAttribute("width", String(pct * 100));
    fill.setAttribute("height", "6");
    fill.setAttribute("rx", "3");
    fill.setAttribute("class", "kpi-bar-fill");
    bar.append(fill);
    wrap.append(bar);
  }

  return wrap;
}

function renderUnitPanel(model, summaryBits) {
  const panel = document.createElement("div");
  panel.className = "chart-panel";
  const title = document.createElement("p");
  title.className = "chart-panel-title";
  title.textContent = "Per unit";
  panel.append(title);

  if (model.unit_label) {
    const caption = document.createElement("p");
    caption.className = "chart-panel-caption";
    caption.textContent = `Per ${model.unit_label}`;
    panel.append(caption);
  }

  const price = model.unit_price;
  const cost = model.unit_cost;
  const margin = model.unit_margin;

  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 100 16");
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("class", "unit-bar");
  svg.setAttribute("aria-hidden", "true");

  // A stacked bar only makes sense when cost fits inside price (margin zero or positive).
  // A negative margin (cost > price) is shown as plain numbers below instead.
  if (isNumericValue(price) && price > 0 && isNumericValue(cost) && cost >= 0 && cost <= price) {
    const costPct = (cost / price) * 100;
    const marginPct = 100 - costPct;
    const costRect = document.createElementNS(SVG_NS, "rect");
    costRect.setAttribute("x", "0");
    costRect.setAttribute("y", "0");
    costRect.setAttribute("width", String(costPct));
    costRect.setAttribute("height", "16");
    costRect.setAttribute("class", "unit-bar-cost");
    svg.append(costRect);
    const marginRect = document.createElementNS(SVG_NS, "rect");
    marginRect.setAttribute("x", String(costPct));
    marginRect.setAttribute("y", "0");
    marginRect.setAttribute("width", String(marginPct));
    marginRect.setAttribute("height", "16");
    marginRect.setAttribute("class", "unit-bar-margin");
    svg.append(marginRect);
  }
  panel.append(svg);

  const labels = document.createElement("div");
  labels.className = "chart-labels";
  const bits = [];
  [["Price", price], ["Cost", cost], ["Margin", margin]].forEach(([label, value]) => {
    const negative = typeof value === "number" && value < 0;
    const row = document.createElement("span");
    row.className = `chart-label${isUnknown(value) ? " chart-label-unknown" : negative ? " chart-label-negative" : ""}`;
    const labelNode = document.createElement("span");
    labelNode.className = "chart-label-name";
    labelNode.textContent = label;
    const valueNode = document.createElement("span");
    valueNode.className = "chart-label-value";
    valueNode.textContent = isUnknown(value) ? "unknown" : money(value);
    row.append(labelNode, valueNode);
    labels.append(row);
    bits.push(`${label.toLowerCase()} ${isUnknown(value) ? "unknown" : money(value)}`);
  });
  panel.append(labels);
  summaryBits.push(`per unit ${bits.join(", ")}`);
  return panel;
}

function renderGoalPanel(model, summaryBits) {
  const panel = document.createElement("div");
  panel.className = "chart-panel";
  const title = document.createElement("p");
  title.className = "chart-panel-title";
  title.textContent = "1-year goal";
  panel.append(title);

  const notes = model.year1_notes;
  const PLANNING_PREFIX = "These are planning targets, not actuals";
  if (notes) {
    panel.title = notes;
    if (notes.startsWith(PLANNING_PREFIX)) {
      const caption = document.createElement("p");
      caption.className = "chart-panel-caption";
      caption.textContent = "Planning targets, not actuals";
      panel.append(caption);
    }
  }

  const revenue = model.year1_revenue;
  const profit = model.year1_net_profit;
  const units = model.target_units;
  const magnitudes = [revenue, profit].filter(isNumericValue).map(Math.abs);
  const scale = Math.max(1, ...magnitudes);
  const hasBars = isNumericValue(revenue) || isNumericValue(profit);

  if (hasBars) {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 100 22");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("class", "goal-bars");
    svg.setAttribute("aria-hidden", "true");
    [["revenue", revenue, 1, "goal-bar-revenue"], ["profit", profit, 13, "goal-bar-profit"]].forEach(
      ([_key, value, y, cls]) => {
        if (!isNumericValue(value)) return;
        const width = Math.max(0, Math.min(100, (Math.abs(value) / scale) * 100));
        const rect = document.createElementNS(SVG_NS, "rect");
        rect.setAttribute("x", "0");
        rect.setAttribute("y", String(y));
        rect.setAttribute("width", String(width));
        rect.setAttribute("height", "8");
        rect.setAttribute("rx", "2");
        rect.setAttribute("class", `${cls}${value < 0 ? " goal-bar-negative" : ""}`);
        svg.append(rect);
      }
    );
    panel.append(svg);
  }

  const labels = document.createElement("div");
  labels.className = "chart-labels";
  const bits = [];
  [["Revenue", revenue], ["Net profit", profit]].forEach(([label, value]) => {
    const negative = typeof value === "number" && value < 0;
    const row = document.createElement("span");
    row.className = `chart-label${isUnknown(value) ? " chart-label-unknown" : negative ? " chart-label-negative" : ""}`;
    const labelNode = document.createElement("span");
    labelNode.className = "chart-label-name";
    labelNode.textContent = label;
    const valueNode = document.createElement("span");
    valueNode.className = "chart-label-value";
    valueNode.textContent = isUnknown(value) ? "unknown" : money(value);
    row.append(labelNode, valueNode);
    labels.append(row);
    bits.push(`${label.toLowerCase()} ${isUnknown(value) ? "unknown" : money(value)}`);
  });
  panel.append(labels);

  const unitsKnown = isNumericValue(units);
  const unitsRow = document.createElement("p");
  unitsRow.className = `chart-units${unitsKnown ? "" : " chart-label-unknown"}`;
  unitsRow.textContent = `Target units: ${unitsKnown ? units.toLocaleString("en-US") : "unknown"}`;
  panel.append(unitsRow);
  bits.push(`target units ${unitsKnown ? units.toLocaleString("en-US") : "unknown"}`);

  if (notes) {
    const details = document.createElement("details");
    details.className = "chart-assumptions";
    const summary = document.createElement("summary");
    summary.textContent = "Assumptions";
    details.append(summary);
    const notesText = document.createElement("p");
    notesText.className = "chart-assumptions-text";
    notesText.textContent = notes;
    details.append(notesText);
    panel.append(details);
  }

  summaryBits.push(`one-year goal ${bits.join(", ")}`);
  return panel;
}

function renderFinancialModel(item) {
  const model = item.financial_model;
  if (!model) return null;
  const hasUnit = [model.unit_price, model.unit_cost, model.unit_margin].some(isNumericValue) || Boolean(model.unit_label);
  const hasGoal = [model.year1_revenue, model.year1_net_profit, model.target_units].some(isNumericValue) || Boolean(model.year1_notes);
  if (!hasUnit && !hasGoal) return null;

  const wrap = document.createElement("div");
  wrap.className = "financial-chart";
  wrap.setAttribute("role", "img");
  const summaryBits = [];
  wrap.append(renderUnitPanel(model, summaryBits));
  wrap.append(renderGoalPanel(model, summaryBits));
  wrap.setAttribute("aria-label", `Financial model. ${summaryBits.join(". ")}.`);
  return wrap;
}

function replaceItem(item) {
  if (!state.data) return;
  const index = state.data.hustles.findIndex((entry) => entry.id === item.id);
  if (index >= 0) state.data.hustles[index] = item;
  render();
}

function archiveHustle(item) {
  return request(`/api/hustles/${item.id}`, {method: "POST", body: {status: "Archived"}})
    .then((payload) => {
      replaceItem(payload.hustle);
      announce(`${item.name} archived.`);
      setMessage("");
    })
    .catch((error) => setMessage(error.message));
}

function restoreHustle(item) {
  const target = item.restore_status || "Backlog";
  return request(`/api/hustles/${item.id}`, {method: "POST", body: {status: target}})
    .then((payload) => {
      replaceItem(payload.hustle);
      announce(`${item.name} restored to ${target}.`);
      setMessage("");
    })
    .catch((error) => setMessage(error.message));
}

function renamePencilIcon() {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 20 20");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const path = document.createElementNS(SVG_NS, "path");
  path.setAttribute(
    "d",
    "M13.4 3.3a1.5 1.5 0 0 1 2.12 0l1.18 1.18a1.5 1.5 0 0 1 0 2.12L7.03 15.3l-3.68.63.63-3.68L13.4 3.3z"
  );
  path.setAttribute("fill", "none");
  path.setAttribute("stroke", "currentColor");
  path.setAttribute("stroke-width", "1.4");
  path.setAttribute("stroke-linecap", "round");
  path.setAttribute("stroke-linejoin", "round");
  svg.append(path);
  return svg;
}

// Pencil opens this group in place of the title button; the title button stays the way to open
// the full card editor, so renaming is a separate, smaller control next to it rather than a
// replacement for the title click.
function renderRenameGroup(item) {
  const group = document.createElement("div");
  group.className = "rename-group";

  const input = document.createElement("input");
  input.type = "text";
  input.id = "rename-input-" + item.id;
  input.className = "rename-input";
  input.value = item.name;
  input.maxLength = 120;
  input.setAttribute("aria-label", `Rename ${item.name}`);

  const actions = document.createElement("div");
  actions.className = "rename-actions";

  const save = document.createElement("button");
  save.type = "button";
  save.className = "save-button";
  save.textContent = "Save";

  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "cancel-button";
  cancel.textContent = "Cancel";

  const error = document.createElement("p");
  error.className = "rename-error";
  error.id = "rename-error-" + item.id;
  error.setAttribute("role", "alert");

  // Guards the blur handler: a click on Save/Cancel (or a successful/aborted save) sets this
  // before the queued blur timeout runs, so blur never double-saves or fires after Cancel.
  let done = false;

  const cancelRename = () => {
    done = true;
    state.renaming = null;
    render();
  };

  const saveRename = () => {
    const next = input.value.trim();
    if (next === item.name) {
      cancelRename();
      return;
    }
    done = true;
    request(`/api/hustles/${item.id}`, {method: "PATCH", body: {name: next}})
      .then((payload) => {
        state.renaming = null;
        replaceItem(payload.hustle);
      })
      .catch((requestError) => {
        done = false;
        error.textContent = requestError.message;
      });
  };

  save.addEventListener("click", (event) => {
    event.stopPropagation();
    saveRename();
  });
  cancel.addEventListener("click", (event) => {
    event.stopPropagation();
    cancelRename();
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      saveRename();
    } else if (event.key === "Escape") {
      event.preventDefault();
      cancelRename();
    }
  });
  input.addEventListener("input", () => {
    if (error.textContent) error.textContent = "";
  });
  input.addEventListener("blur", () => {
    window.setTimeout(() => {
      if (done || group.contains(document.activeElement)) return;
      saveRename();
    }, 0);
  });

  [group, input, actions, save, cancel].forEach((node) => {
    node.addEventListener("pointerdown", (event) => event.stopPropagation());
    node.addEventListener("touchstart", (event) => event.stopPropagation(), {passive: true});
  });

  actions.append(save, cancel);
  group.append(input, actions, error);
  return group;
}

function renderCard(item, options = {}) {
  const card = document.createElement("article");
  card.className = "hustle-card";
  if (item.blocked) card.classList.add("is-blocked");
  if (item.stale) card.classList.add("is-stale");
  card.dataset.id = String(item.id);
  card.dataset.title = item.name;

  const head = document.createElement("div");
  head.className = "hustle-head";

  const archived = item.status === "Archived";
  const draggable = options.draggable !== false && !archived;
  if (draggable) {
    const handle = document.createElement("button");
    handle.type = "button";
    handle.className = "drag-handle";
    handle.id = "reorder-" + item.id;
    handle.title = "Drag to reorder. Alt plus Up or Down arrow also moves it.";
    handle.setAttribute("aria-label", `Reorder ${item.name}`);
    head.append(handle);
  }

  const titleWrap = document.createElement("div");
  titleWrap.className = "hustle-title-wrap";

  if (state.renaming === item.id) {
    titleWrap.append(renderRenameGroup(item));
  } else {
    const title = document.createElement("button");
    title.type = "button";
    title.id = "hustle-" + item.id;
    title.className = "hustle-title";
    title.textContent = item.name;
    title.setAttribute("aria-expanded", String(state.editing === item.id));
    title.addEventListener("click", () => {
      state.editing = state.editing === item.id ? null : item.id;
      render();
    });

    const renameButton = document.createElement("button");
    renameButton.type = "button";
    renameButton.className = "rename-button";
    renameButton.setAttribute("aria-label", `Rename ${item.name}`);
    renameButton.title = "Rename";
    renameButton.append(renamePencilIcon());
    renameButton.addEventListener("pointerdown", (event) => event.stopPropagation());
    renameButton.addEventListener("click", (event) => {
      event.stopPropagation();
      state.renaming = item.id;
      render();
      const input = byId("rename-input-" + item.id);
      if (input) {
        input.focus();
        input.select();
      }
    });

    titleWrap.append(title, renameButton);
  }

  const statusBadge = document.createElement("span");
  statusBadge.className = "hustle-status";
  statusBadge.textContent = item.status;
  statusBadge.dataset.status = item.status;
  head.append(titleWrap, statusBadge);
  card.append(head);

  if (item.one_liner) {
    const oneLiner = document.createElement("p");
    oneLiner.className = "hustle-one-liner";
    oneLiner.textContent = item.one_liner;
    card.append(oneLiner);
  }

  if (item.status_line) {
    const status = document.createElement("p");
    status.className = "hustle-meta";
    status.textContent = item.status_line;
    card.append(status);
  }

  const kpiStrip = renderLeadingMetric(item);
  if (kpiStrip) card.append(kpiStrip);

  const financialChart = renderFinancialModel(item);
  if (financialChart) card.append(financialChart);

  if (item.next_step) {
    const next = document.createElement("p");
    next.className = "hustle-next";
    next.innerHTML = `<strong>Next</strong> ${escapeHtml(item.next_step)}`;
    if (item.next_step_due) {
      const due = document.createElement("span");
      due.textContent = `Due ${dateLabel(item.next_step_due)}`;
      due.className = item.due_overdue ? "due-overdue" : "";
      next.append(due);
    }
    card.append(next);
  }

  if (item.owner) {
    const owner = document.createElement("p");
    owner.className = "hustle-owner";
    owner.textContent = item.owner;
    owner.setAttribute("aria-label", "Owner " + item.owner);
    card.append(owner);
  }

  if (item.blocked) {
    const blocker = document.createElement("p");
    blocker.className = "hustle-blocker";
    blocker.innerHTML = `<span class="blocker-label">Blocked:</span> ${escapeHtml(item.blocker)}`;
    card.append(blocker);
  }

  const cash = document.createElement("p");
  cash.className = "hustle-cash";
  [["In", item.cash_in], ["Out", item.cash_out], ["Net", item.net]].forEach(([label, value], index) => {
    if (index > 0) {
      const gap = document.createElement("span");
      gap.className = "cash-gap";
      gap.setAttribute("aria-hidden", "true");
      cash.append(gap);
    }
    const strong = document.createElement("strong");
    if (isUnknown(value)) strong.className = "cash-unknown";
    else if (label === "Net" && Number(value) < 0) strong.className = "net-negative";
    const labelNode = document.createElement("span");
    labelNode.className = "cash-label";
    labelNode.textContent = label;
    const valueNode = document.createElement("span");
    valueNode.className = isUnknown(value) ? "cash-value" : "cash-value tnum-mono";
    valueNode.textContent = money(value);
    strong.append(labelNode, " ", valueNode);
    cash.append(strong);
  });
  card.append(cash);

  const updated = document.createElement("p");
  updated.className = "hustle-meta";
  // Friendly stamp ("Dec 10, 4:46 PM") instead of the raw ISO text. The raw value stays in the tooltip.
  const stampDate = item.last_updated ? new Date(item.last_updated) : null;
  const stamp = stampDate && !Number.isNaN(stampDate.getTime())
    ? stampDate.toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })
    : "";
  updated.classList.add("updated");
  updated.textContent = relativeUpdated(item);
  if (stamp) updated.title = stamp;


  if (item.stale) {
    const stale = document.createElement("p");
    stale.className = "hustle-stale";
    stale.textContent = "Stale, not updated in 7+ days";
    card.append(stale);
  }

  const preview = document.createElement("button");
  preview.type = "button";
  preview.className = `note-preview${item.notes ? "" : " is-empty"}`;
  preview.textContent = item.notes || "+ Add note";
  preview.title = "Open notes";
  preview.addEventListener("click", () => {
    state.editing = item.id;
    render();
    const input = byId("notes-" + item.id);
    if (input) input.focus();
  });
  const archiveToggle = document.createElement("button");
  archiveToggle.type = "button";
  if (archived) {
    archiveToggle.className = "restore-button";
    archiveToggle.textContent = "Restore";
    archiveToggle.setAttribute("aria-label", `Restore ${item.name}`);
    archiveToggle.addEventListener("click", () => restoreHustle(item));
  } else {
    archiveToggle.className = "archive-button";
    archiveToggle.textContent = "Archive";
    archiveToggle.setAttribute("aria-label", `Archive ${item.name}`);
    archiveToggle.addEventListener("click", () => archiveHustle(item));
  }

  const footer = document.createElement("div");
  footer.className = "project-footer";
  const owner = card.querySelector(".hustle-owner");
  if (owner) footer.append(owner);
  footer.append(updated, preview, archiveToggle);
  card.append(footer);

  if (state.editing === item.id) {
    const editor = document.createElement("div");
    editor.className = "hustle-editor";
    const fields = [
      ["Name", "text", item.name, "name", {maxLength: 120}],
      ["Status", "select", item.status, "status"],
      ["Status line", "text", item.status_line, "status_line"],
      ["Next step", "text", item.next_step, "next_step"],
      ["Due", "date", item.next_step_due, "next_step_due"],
      ["Owner", "text", item.owner, "owner"],
      ["Blocker", "text", item.blocker, "blocker"],
      ["Cash in", "number", item.cash_in, "cash_in", {placeholder: "unknown"}],
      ["Cash out", "number", item.cash_out, "cash_out", {placeholder: "unknown"}],
      ["One-liner", "text", item.one_liner, "one_liner", {wide: true, maxLength: ONE_LINER_MAX, placeholder: "One sentence description"}],
    ];
    fields.forEach(([label, type, value, name, extra]) => {
      const made = field(label, type, value, name, {id: item.id, maxLength: name === "owner" ? 80 : undefined, ...(extra || {})});
      if (type === "number") {
        made.input.min = "0";
        made.input.step = "0.01";
      }
      made.input.addEventListener("change", () => saveField(item, name, made.input));
      editor.append(made.wrapper);
    });

    const leadingMetric = item.leading_metric || {};
    [
      ["Metric name", leadingMetric.name, "name", {placeholder: "e.g. Subscribers"}],
      ["Current", leadingMetric.current, "current", {placeholder: "e.g. 42 or 12k"}],
      ["1-year target", leadingMetric.year1_target, "year1_target", {placeholder: "e.g. 500"}],
      ["Metric unit", leadingMetric.unit, "unit", {placeholder: "e.g. orders/mo", maxLength: LEADING_METRIC_UNIT_MAX}],
    ].forEach(([label, value, name, extra]) => {
      const made = nestedField(label, value, "leading_metric", name, {id: item.id, ...extra});
      made.input.addEventListener("change", () => saveNestedField(item, "leading_metric", name, made.input));
      editor.append(made.wrapper);
    });

    const financialModel = item.financial_model || {};
    [
      ["Unit label", financialModel.unit_label, "unit_label", {wide: true, maxLength: UNIT_LABEL_MAX, placeholder: "e.g. monthly vendor subscriber"}],
      ["Unit price", financialModel.unit_price, "unit_price", {numeric: true}],
      ["Unit cost", financialModel.unit_cost, "unit_cost", {numeric: true}],
      ["Unit margin", financialModel.unit_margin, "unit_margin", {numeric: true, allowNegative: true}],
      ["Target units", financialModel.target_units, "target_units", {numeric: true, step: "1"}],
      ["1-year revenue", financialModel.year1_revenue, "year1_revenue", {numeric: true}],
      ["1-year net profit", financialModel.year1_net_profit, "year1_net_profit", {numeric: true, allowNegative: true}],
      ["1-year notes", financialModel.year1_notes, "year1_notes", {wide: true, maxLength: YEAR1_NOTES_MAX, placeholder: "Planning assumptions"}],
    ].forEach(([label, value, name, extra]) => {
      const made = nestedField(label, value, "financial_model", name, {id: item.id, placeholder: "unknown", ...extra});
      made.input.addEventListener("change", () => saveNestedField(item, "financial_model", name, made.input));
      editor.append(made.wrapper);
    });

    const notes = document.createElement("div");
    notes.className = "hustle-field hustle-field-wide";
    const notesLabel = document.createElement("label");
    notesLabel.textContent = "Notes";
    notesLabel.htmlFor = `notes-${item.id}`;
    notes.append(notesLabel);
    const notesInput = document.createElement("textarea");
    notesInput.id = notesLabel.htmlFor;
    notesInput.value = item.notes || "";
    notesInput.maxLength = 10000;
    notesInput.placeholder = "What is this, why does it matter, what decision is needed?";
    notesInput.addEventListener("blur", () => {
      if (document.activeElement !== notesInput && notesInput.value !== (item.notes || "")) {
        request(`/api/hustles/${item.id}/notes`, {
          method: "POST",
          body: {notes: notesInput.value},
        }).then((payload) => replaceItem(payload.hustle)).catch((error) => setMessage(error.message));
      }
    });
    notesInput.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        notesInput.value = item.notes || "";
        notesInput.blur();
      }
      if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        notesInput.blur();
      }
    });
    notes.append(notesInput);
    editor.append(notes);
    card.append(editor);
  }

  return card;
}

const GROUP_META = {
  Working: {label: "Working", collapsible: false},
  Building: {label: "Building", collapsible: false},
  Backlog: {label: "Backlog", collapsible: true},
  Archived: {label: "Archived", collapsible: false},
};

function groupListId(key) {
  // "archived-list" is already the id of the bottom Archived(N) panel, so the inline
  // search-only Archived group (Status mode) uses a different id to avoid a clash.
  return key === "Archived" ? "archived-group-list" : `${key.toLowerCase()}-list`;
}

function renderGroupSection(group, options) {
  const meta = GROUP_META[group.key] || {label: group.key, collapsible: false};
  const section = document.createElement("section");
  section.className = "hustle-group";
  section.dataset.status = group.key;

  const forceOpen = options.searchActive;
  const open = meta.collapsible ? (forceOpen || getBacklogOpen()) : true;
  const header = document.createElement(meta.collapsible ? "button" : "h3");
  header.className = `hustle-group-title${meta.collapsible ? " hustle-group-toggle" : ""}`;
  header.textContent = `${meta.label} (${group.items.length})`;
  if (meta.collapsible) {
    header.type = "button";
    header.setAttribute("aria-expanded", String(open));
    header.disabled = forceOpen;
    header.addEventListener("click", () => {
      setBacklogOpen(!getBacklogOpen());
      render();
    });
  }
  section.append(header);

  const list = document.createElement("div");
  list.className = "hustle-list";
  list.id = groupListId(group.key);
  list.dataset.status = group.key;
  list.hidden = meta.collapsible && !open;
  list.setAttribute("aria-live", "polite");
  const draggable = options.draggable && group.key !== "Archived";
  list.append(...group.items.map((item) => renderCard(item, {draggable})));
  if (!group.items.length) {
    const blank = document.createElement("p");
    blank.className = "empty";
    blank.textContent = `No ${meta.label.toLowerCase()} hustles.`;
    list.append(blank);
  }
  section.append(list);
  return section;
}

function renderFlatSection(items, options) {
  const section = document.createElement("section");
  section.className = "hustle-group hustle-group-flat";

  const list = document.createElement("div");
  list.className = "hustle-list";
  list.id = "flat-list";
  list.dataset.flat = "1";
  list.setAttribute("aria-live", "polite");
  list.append(...items.map((item) => renderCard(item, {draggable: options.draggable && item.status !== "Archived"})));
  if (!items.length) {
    const blank = document.createElement("p");
    blank.className = "empty";
    blank.textContent = "No hustles.";
    list.append(blank);
  }
  section.append(list);
  return section;
}

function render() {
  if (!state.data) return;
  const items = state.data.hustles;
  const byStatus = (key) => items.filter((item) => item.status === key);
  byId("working-count").textContent = byStatus("Working").length;
  byId("building-count").textContent = byStatus("Building").length;
  byId("backlog-count").textContent = byStatus("Backlog").length;
  const active = items.filter((item) => item.status !== "Archived");
  const archivedItems = byStatus("Archived");
  const blocked = active.filter(item => item.blocked).length;
  const stale = active.filter(item => item.stale).length;
  byId("summary").textContent = [
    blocked ? blocked + " blocked" : "", stale ? stale + " stale" : ""
  ].filter(Boolean).join(" · ");

  const view = HustleSort.buildView(items, state.sortMode, state.query);
  const rawQuery = state.query.trim();

  const searchStatus = byId("search-status");
  if (view.searchActive) {
    searchStatus.hidden = false;
    searchStatus.textContent = `Showing ${view.matches} of ${view.total}`;
  } else {
    searchStatus.hidden = true;
    searchStatus.textContent = "";
  }

  const draggable = HustleSort.dragEnabled(state.sortMode, view.searchActive);

  const focusedEl = document.activeElement;
  const activeId = focusedEl && focusedEl.id ? focusedEl.id : null;

  const sections = byId("hustle-sections");
  const empty = byId("search-empty");
  if (view.searchActive && view.matches === 0) {
    sections.replaceChildren();
    empty.hidden = false;
    empty.textContent = `No hustles match "${rawQuery}".`;
  } else {
    empty.hidden = true;
    empty.textContent = "";
    if (state.sortMode === "status") {
      sections.replaceChildren(
        ...view.groups.map((group) => renderGroupSection(group, {searchActive: view.searchActive, draggable}))
      );
    } else {
      sections.replaceChildren(renderFlatSection(view.groups.flatMap((group) => group.items), {draggable}));
    }
  }

  const archivedLinkRow = byId("archived-link-row");
  const archivedList = byId("archived-list");
  const archivedToggle = byId("archived-toggle");
  const showArchivedToggle = !view.searchActive && archivedItems.length > 0;
  archivedLinkRow.hidden = !showArchivedToggle;
  archivedToggle.textContent = `Archived (${archivedItems.length})`;
  archivedToggle.setAttribute("aria-expanded", String(state.archivedOpen));
  archivedList.hidden = !(showArchivedToggle && state.archivedOpen);
  archivedList.replaceChildren(...archivedItems.map((item) => renderCard(item, {draggable: false})));

  if (activeId) {
    const again = document.getElementById(activeId);
    if (again && typeof again.focus === "function") again.focus({preventScroll: true});
  }
}

async function load() {
  try {
    const data = await request("/api/hustles");
    state.data = data;
    render();
  } catch (error) {
    setMessage(error.message);
  }
}

async function saveOrder(list) {
  // Scoped to one status group: the ids sent are exactly the cards in that group's list, so
  // the server can never interpret a drag as a status change (see hustle.reorder).
  const status = list.dataset.status;
  const ids = [...list.querySelectorAll(".hustle-card")].map((card) => Number(card.dataset.id));
  try {
    state.data = await request("/api/hustles/reorder", {method: "POST", body: {status, ids}});
    state.editing = null;
    render();
  } catch (error) {
    setMessage(error.message);
    await load();
  }
}

async function saveManualOrder(list) {
  // Your order mode is one flat list spanning Working/Building/Backlog, but the server only
  // ever reorders within a single status group (a drag can never silently change a status).
  // So a flat drag is saved as one /api/hustles/reorder call per status group, each carrying
  // that group's ids in their new relative order.
  const ids = [...list.querySelectorAll(".hustle-card")].map((card) => Number(card.dataset.id));
  const byHustleId = new Map(state.data.hustles.map((item) => [item.id, item]));
  const ordered = ids.map((id) => byHustleId.get(id)).filter(Boolean);
  const grouped = HustleSort.idsByStatus(ordered);
  try {
    let payload = state.data;
    for (const status of Object.keys(grouped)) {
      payload = await request("/api/hustles/reorder", {method: "POST", body: {status, ids: grouped[status]}});
    }
    state.data = payload;
    state.editing = null;
    render();
  } catch (error) {
    setMessage(error.message);
    await load();
  }
}

function persistOrder(list) {
  return list.dataset.flat === "1" ? saveManualOrder(list) : saveOrder(list);
}

function moveCard(list, card, target) {
  if (!target) return;
  if (target === card.nextElementSibling) list.insertBefore(target, card);
  else list.insertBefore(card, target);
}

function dragEnabledNow() {
  return HustleSort.dragEnabled(state.sortMode, Boolean(state.query.trim()));
}

function makeSortable() {
  // Delegated from the common wrapper: each .hustle-list (one per active status group in
  // Status mode, or the single flat list in Your order mode) is its own drag/keyboard-reorder
  // scope, found via closest() on the event target.
  const root = byId("hustle-sections");
  root.addEventListener("keydown", (event) => {
    if (!dragEnabledNow()) return;
    if (!event.altKey || !["ArrowUp", "ArrowDown"].includes(event.key)) return;
    if (["INPUT", "TEXTAREA", "SELECT"].includes(event.target.tagName)) return;
    const card = event.target.closest(".hustle-card");
    if (!card) return;
    const list = card.closest(".hustle-list");
    if (!list) return;
    const cards = [...list.children].filter((node) => node.classList.contains("hustle-card"));
    const index = cards.indexOf(card);
    const target = event.key === "ArrowUp" ? cards[index - 1] : cards[index + 1];
    if (!target) {
      announce(event.key === "ArrowUp" ? "Already first." : "Already last.");
      return;
    }
    event.preventDefault();
    moveCard(list, card, event.key === "ArrowUp" ? target : target.nextElementSibling);
    announce(`${card.dataset.title} moved to position ${[...list.children].indexOf(card) + 1} of ${cards.length}.`);
    state.data.sort_mode = "manual";
    window.clearTimeout(list._saveTimer);
    list._saveTimer = window.setTimeout(() => persistOrder(list), 300);
  });

  root.addEventListener("pointerdown", (event) => {
    if (!dragEnabledNow()) return;
    const handle = event.target.closest(".drag-handle");
    if (!handle || event.button !== 0 || state.dragging) return;
    const card = handle.closest(".hustle-card");
    if (!card) return;
    const list = card.closest(".hustle-list");
    if (!list) return;
    event.preventDefault();
    state.dragging = true;
    const rect = card.getBoundingClientRect();
    const placeholder = document.createElement("div");
    placeholder.className = "drop-placeholder";
    placeholder.style.height = `${rect.height}px`;
    list.insertBefore(placeholder, card);
    card.classList.add("dragging");
    card.style.position = "fixed";
    card.style.left = `${rect.left}px`;
    card.style.top = `${rect.top}px`;
    card.style.width = `${rect.width}px`;
    card.style.zIndex = "20";
    card.style.pointerEvents = "none";
    const offsetY = event.clientY - rect.top;
    announce(`Dragging ${card.dataset.title}.`);

    const place = (clientY) => {
      const others = [...list.children].filter((node) => node !== card && node !== placeholder);
      const before = others.find((node) => {
        const box = node.getBoundingClientRect();
        return clientY < box.top + box.height / 2;
      }) || null;
      if (before !== placeholder.nextSibling) list.insertBefore(placeholder, before);
    };

    const cleanup = (cancelled) => {
      document.removeEventListener("pointermove", onMove);
      document.removeEventListener("pointerup", onUp);
      document.removeEventListener("pointercancel", onCancel);
      card.classList.remove("dragging");
      card.removeAttribute("style");
      if (cancelled) {
        list.insertBefore(card, placeholder);
        placeholder.remove();
      } else {
        list.insertBefore(card, placeholder);
        placeholder.remove();
        state.data.sort_mode = "manual";
        persistOrder(list);
      }
      state.dragging = false;
    };

    const onMove = (moveEvent) => {
      card.style.top = `${moveEvent.clientY - offsetY}px`;
      place(moveEvent.clientY);
    };
    const onUp = () => cleanup(false);
    const onCancel = () => cleanup(true);
    document.addEventListener("pointermove", onMove);
    document.addEventListener("pointerup", onUp);
    document.addEventListener("pointercancel", onCancel);
  });
}

const sortSelect = byId("sort-select");
sortSelect.value = state.sortMode;
sortSelect.addEventListener("change", () => {
  const mode = HustleSort.MODES.includes(sortSelect.value) ? sortSelect.value : HustleSort.DEFAULT_MODE;
  state.sortMode = mode;
  HustleSort.setMode(safeStorage(), mode);
  render();
});

const searchInput = byId("hustle-search");
const searchClear = byId("hustle-search-clear");

function updateSearchClear() {
  searchClear.hidden = searchInput.value.trim() === "";
}

function setSearchQuery(value) {
  searchInput.value = value;
  state.query = value;
  updateSearchClear();
  render();
}

searchInput.addEventListener("input", () => setSearchQuery(searchInput.value));
searchInput.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && searchInput.value) {
    event.preventDefault();
    setSearchQuery("");
  }
});
searchClear.addEventListener("click", () => {
  setSearchQuery("");
  searchInput.focus();
});
updateSearchClear();

const dialog = byId("hustle-dialog");
byId("open-hustle").addEventListener("click", () => {
  byId("hustle-error").textContent = "";
  dialog.showModal();
  byId("add-name").focus();
});
byId("cancel-hustle").addEventListener("click", () => dialog.close());

byId("add-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = byId("add-name");
  const name = input.value.trim();
  const status = byId("add-status").value;
  if (!name || !state.data || input.readOnly) return;
  input.readOnly = true;
  try {
    const payload = await request("/api/hustles", {method: "POST", body: {name, status}});
    state.data.hustles.push(payload.hustle);
    input.value = "";
    dialog.close();
    await load();
  } catch (error) {
    byId("hustle-error").textContent = error.message;
  } finally {
    input.readOnly = false;
  }
});

byId("archived-toggle").addEventListener("click", () => {
  state.archivedOpen = !state.archivedOpen;
  render();
});

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") load();
});

makeSortable();
load();

window.setInterval(() => {
  if (document.visibilityState !== "visible" || state.editing !== null || state.renaming !== null || state.dragging) return;
  load();
}, 30000);
