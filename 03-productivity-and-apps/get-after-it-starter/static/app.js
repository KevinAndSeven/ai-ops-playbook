"use strict";

const state = {
  today: null,
  plan: null,
  otherOpen: true,
  laterOpen: false,
  unparsedOpen: false,
  expanded: new Set(),
  dragging: false,
  completing: new Set(),
  pointerDown: false,
  queuedRender: false,
  lastTodayJson: null,
  refocus: null,
  pendingUndo: null,
  drafts: new Map(),
  noteActionPointer: false,
};

const byId = (id) => document.getElementById(id);

function makeElement(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function announce(message) {
  const live = byId("sr-live");
  live.textContent = "";
  window.setTimeout(() => { live.textContent = message; }, 30);
}

function hideToast() {
  const toast = byId("toast");
  toast.hidden = true;
  state.pendingUndo = null;
  window.clearTimeout(showToast.timer);
}

function showToast(message, isError = false, duration = 3500) {
  const toast = byId("toast");
  if (!isError && state.pendingUndo && toast.querySelector(".toast-undo")) {
    announce(message);
    return;
  }
  toast.replaceChildren();
  toast.textContent = message;
  toast.classList.toggle("error", isError);
  toast.hidden = false;
  state.pendingUndo = null;
  window.clearTimeout(showToast.timer);
  announce(message);
  showToast.timer = window.setTimeout(() => {
    toast.hidden = true;
  }, duration);
}

function showUndoToast(label, title, taskId, undoId, note) {
  const toast = byId("toast");
  toast.replaceChildren();
  toast.classList.remove("error");
  const shown = displayTitle(title);
  const text = note ? `${note} ${label}: ${shown}` : `${label}: ${shown}`;
  toast.append(makeElement("span", "toast-text", text));
  const button = makeElement("button", "toast-undo", "Undo");
  button.type = "button";
  button.setAttribute("aria-label", `Undo ${label}: ${shown}`);
  button.addEventListener("click", () => performUndo());
  toast.append(button);
  toast.hidden = false;
  state.pendingUndo = {label, title, taskId, undoId};
  announce(`${text}. Press U to undo.`);
  window.clearTimeout(showToast.timer);
  let extended = false;
  const expire = () => {
    if (!extended && toast.contains(document.activeElement)) {
      extended = true;
      showToast.timer = window.setTimeout(expire, 8000);
      return;
    }
    hideToast();
  };
  showToast.timer = window.setTimeout(expire, 12000);
}

async function performUndo() {
  if (state.undoing) return;
  const pending = state.pendingUndo;
  if (!pending) return;
  state.undoing = true;
  state.pendingUndo = null;
  try {
    await request(`/api/tasks/${pending.taskId}/undo`, {method: "POST", body: {undo_id: pending.undoId}});
    hideToast();
    state.refocus = {taskId: pending.taskId, selector: ".task-title-button"};
    await loadToday();
    if (state.laterOpen) await loadLater();
    showToast(`Undone: ${displayTitle(pending.title)}`);
  } catch (error) {
    if (!error.status) {
      showUndoToast(pending.label, pending.title, pending.taskId, pending.undoId, "Can't reach the list.");
      return;
    }
    hideToast();
    showToast(error.message || "Could not undo.", true);
  } finally {
    state.undoing = false;
  }
}

async function request(path, options = {}) {
  const settings = {method: options.method || "GET", headers: {"X-Session": document.querySelector('meta[name="session"]').content}};
  if (options.body !== undefined) {
    settings.headers["Content-Type"] = "application/json";
    settings.headers["X-GAIL"] = "1";
    settings.body = JSON.stringify(options.body);
  }
  let response;
  try {
    response = await fetch(path, settings);
  } catch (error) {
    throw new Error("Can't reach the list.");
  }
  let payload;
  try {
    payload = await response.json();
  } catch (error) {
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

async function mutate(path, body = {}, meta = null) {
  try {
    const payload = await request(path, {method: "POST", body});
    if (meta?.animation) await meta.animation;
    if (meta && payload.undo_id) {
      showUndoToast(payload.label || "Done", meta.title, payload.task.id, payload.undo_id);
    }
    await loadToday();
    if (state.laterOpen) await loadLater();
    return true;
  } catch (error) {
    if (error.status === 409) {
      const payload = error.payload || {};
      if (meta && payload.undo_id) {
        showUndoToast("Must-dos are full", meta.title, payload.task.id, payload.undo_id);
      } else {
        showToast(error.message || "Close one to add.", true);
      }
      await loadToday();
      return true;
    }
    showToast(error.message || "Request failed.", true);
    return false;
  }
}

function taskAction(task, action, body = {}) {
  return mutate(`/api/tasks/${task.id}/${action}`, body, {title: task.title});
}


function taskContextBlock(task) {
  const dateValue = (state.today && state.today.date) || task.plan_date || "";
  const dateLine = dateValue ? prettyDate(dateValue) : "";
  const note = (task.notes || "").trim() || "(no note)";
  const status = task.status || "open";
  return [
    task.title,
    `Note: ${note}`,
    `Status: ${status}`,
    `Date: ${dateLine}`,
    "From The Get After It List",
  ].join("\n");
}

function copyWithTextarea(text) {
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.top = "0";
  area.style.left = "-9999px";
  document.body.append(area);
  area.focus();
  area.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch (error) {
    ok = false;
  }
  area.remove();
  return ok;
}

async function copyText(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (error) {
      // Use the textarea fallback below.
    }
  }
  return copyWithTextarea(text);
}

function copyModalOpen() {
  return Boolean(byId("copy-modal"));
}

function showCopyModal(text) {
  const existing = byId("copy-modal");
  if (existing) existing.remove();
  const opener = document.activeElement;
  const modal = makeElement("dialog", "copy-modal");
  modal.id = "copy-modal";
  modal.setAttribute("aria-label", "Copy task context");
  const box = makeElement("div", "copy-modal-box");
  box.append(makeElement("p", "copy-modal-title", "Copy this for your assistant"));
  const area = makeElement("textarea", "copy-modal-text");
  area.value = text;
  area.readOnly = true;
  area.rows = 8;
  box.append(area);
  const actions = makeElement("div", "copy-modal-actions");
  const close = makeElement("button", "small-action", "Close");
  close.type = "button";
  const dismiss = () => {
    if (modal.open) modal.close();
    modal.remove();
    document.body.classList.remove("sheet-open");
    if (opener && typeof opener.focus === "function") opener.focus();
  };
  close.addEventListener("click", dismiss);
  actions.append(close);
  box.append(actions);
  modal.append(box);
  modal.addEventListener("click", (event) => {
    if (event.target === modal) dismiss();
  });
  modal.addEventListener("cancel", (event) => {
    event.preventDefault();
    dismiss();
  });
  document.body.append(modal);
  // Phones: the bottom tab bar hides while a sheet is open (nav.css, body.sheet-open).
  document.body.classList.add("sheet-open");
  if (typeof modal.showModal === "function") modal.showModal();
  else modal.setAttribute("open", "");
  area.focus();
  area.select();
}

async function copyForAssistant(task) {
  const text = taskContextBlock(task);
  const copied = await copyText(text);
  if (!copied) {
    showCopyModal(text);
    return;
  }
  showToast("Copied for your assistant", false, 4000);
}

function chatIcon() {
  const path = svgEl("path", {d: "M5 5h14a1.5 1.5 0 0 1 1.5 1.5v8.5A1.5 1.5 0 0 1 19 16.5h-8.5L6 20v-3.5H5A1.5 1.5 0 0 1 3.5 15V6.5A1.5 1.5 0 0 1 5 5z"});
  return svgIcon([path], {
    class: "chat-icon",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "1.6",
    "stroke-linejoin": "round",
  });
}

function chatButton(task) {
  const button = makeElement("button", "chat-button");
  button.type = "button";
  button.setAttribute("aria-label", `Copy context for ${task.title}`);
  button.title = "Copy for assistant";
  button.append(chatIcon());
  button.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    copyForAssistant(task);
  });
  return button;
}

function prettyDate(value) {
  const date = new Date(`${value}T12:00:00`);
  return date.toLocaleDateString("en-US", {weekday: "short", month: "short", day: "numeric"});
}

function svgEl(name, attrs) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", name);
  Object.entries(attrs || {}).forEach(([key, value]) => node.setAttribute(key, value));
  return node;
}

function svgIcon(children, attrs) {
  const svg = svgEl("svg", Object.assign({
    viewBox: "0 0 24 24",
    "aria-hidden": "true",
    focusable: "false",
  }, attrs || {}));
  children.forEach((child) => svg.append(child));
  return svg;
}

function gripIcon() {
  const svg = svgIcon([], {fill: "currentColor"});
  [[9, 6], [15, 6], [9, 12], [15, 12], [9, 18], [15, 18]].forEach(([cx, cy]) => {
    svg.append(svgEl("circle", {cx: String(cx), cy: String(cy), r: "1.6"}));
  });
  return svg;
}

function chevronIcon() {
  const path = svgEl("path", {d: "M9 5l7 7-7 7"});
  return svgIcon([path], {
    class: "chev",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "2.4",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
  });
}

function checkIcon() {
  const path = svgEl("path", {d: "M6.5 12.5l3.8 3.8 7.2-8"});
  return svgIcon([path], {
    fill: "none",
    "stroke-width": "2.4",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    stroke: "currentColor",
  });
}

function titleParts(title) {
  const match = /^\[([^\]]+)\]\s*/.exec(title || "");
  if (!match) return {tag: null, text: title || ""};
  return {tag: match[1], text: title.slice(match[0].length)};
}

function displayTitle(title) {
  return titleParts(title).text;
}

function ownerTag(tag) {
  const node = makeElement("span", "task-tag", tag || "");
  if (!tag) node.setAttribute("aria-hidden", "true");
  return node;
}

function prefersReducedMotion() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

async function beginComplete(task, row) {
  if (state.completing.has(task.id)) return;
  state.completing.add(task.id);
  if (row) row.classList.add("is-completing");
  // Send immediately so navigating to another tab during the check does not lose the write.
  const animation = prefersReducedMotion() ? null : new Promise(resolve => window.setTimeout(resolve, 310));
  try {
    await mutate(`/api/tasks/${task.id}/complete`, {}, {title: task.title, animation});
  } finally {
    state.completing.delete(task.id);
    if (row) row.classList.remove("is-completing");
  }
}

function addBadge(container, text, className = "badge") {
  container.append(makeElement("span", className, text));
}

function actionButton(text, action) {
  const button = makeElement("button", "small-action", text);
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}

async function saveNote(task, value, options = {}) {
  const next = value.trim();
  if (next === (task.notes || "").trim()) return "unchanged";
  const previous = task.notes;
  task.notes = next || null;
  try {
    await request(`/api/tasks/${task.id}/notes`, {method: "POST", body: {notes: next}});
    state.drafts.delete(task.id);
    showToast("Note saved.", false, 1800);
    if (options.reload !== false) {
      await loadToday();
      if (state.laterOpen) await loadLater();
    }
    return "saved";
  } catch (error) {
    task.notes = previous;
    showToast(error.message || "Could not save the note.", true);
    return "failed";
  }
}

function notePanel(task, options = {}) {
  const panel = makeElement("div", "note-panel");
  const input = makeElement("textarea", "note-input");
  input.rows = 4;
  input.value = state.drafts.has(task.id) ? state.drafts.get(task.id) : (task.notes || "");
  input.maxLength = 10000;
  input.placeholder = "What is this, why does it matter, what decision is needed?";
  input.setAttribute("aria-label", `Notes for ${task.title}`);
  input.addEventListener("input", () => state.drafts.set(task.id, input.value));
  let cancelled = false;
  let finished = false;
  let saving = false;
  const finish = async (save) => {
    if (finished || saving) return;
    if (save) {
      saving = true;
      const result = await saveNote(task, input.value, {reload: false});
      saving = false;
      if (result === "failed") {
        state.expanded.add(task.id);
        if (document.body.contains(input)) input.focus();
        else renderAll();
        return;
      }
    } else {
      state.drafts.delete(task.id);
    }
    finished = true;
    state.expanded.delete(task.id);
    const active = document.activeElement;
    if (!active || active === document.body || active === document.documentElement || panel.contains(active)) {
      state.refocus = {taskId: task.id, selector: ".task-title-button"};
    }
    renderAll();
  };
  const afterSave = (fn) => async () => {
    if (saving || finished) return;
    saving = true;
    finished = true;
    state.expanded.delete(task.id);
    const result = await saveNote(task, input.value, {reload: false});
    saving = false;
    if (result === "failed") {
      finished = false;
      state.expanded.add(task.id);
      if (document.body.contains(input)) input.focus();
      return;
    }
    state.drafts.delete(task.id);
    state.noteActionPointer = false;
    const ok = await fn();
    if (ok === false) renderAll();
    return ok;
  };
  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      cancelled = true;
      finish(false);
    } else if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      finish(true);
    }
  });
  input.addEventListener("blur", (event) => {
    if (cancelled || finished || saving) return;
    if (state.noteActionPointer) return;
    if (event.relatedTarget && panel.contains(event.relatedTarget)) return;
    finish(true);
  });
  panel.append(input);
  const hint = makeElement("p", "note-hint");
  hint.append(document.createTextNode("Saves when you click away."));
  hint.append(makeElement("span", "note-hint-keys", " Cmd+Enter saves, Esc cancels."));
  panel.append(hint);
  const actions = makeElement("div", "note-actions");
  actions.addEventListener("pointerdown", () => { state.noteActionPointer = true; }, true);
  const clearActionPointer = () => { state.noteActionPointer = false; };
  actions.addEventListener("pointerup", clearActionPointer);
  actions.addEventListener("pointercancel", clearActionPointer);
  actions.addEventListener("pointerleave", clearActionPointer);
  if (options.today) {
    actions.append(actionButton("Today", afterSave(() => taskAction(task, "today"))));
  } else {
    actions.append(actionButton("Later", afterSave(() => taskAction(task, "later"))));
  }
  if (options.drop || !options.today) {
    actions.append(actionButton("Drop", afterSave(() => taskAction(task, "drop"))));
  }
  if (task.must_do) {
    actions.append(actionButton("Remove must-do", afterSave(() => taskAction(task, "must_do", {value: false}))));
  } else {
    actions.append(actionButton("Make must-do", afterSave(() => taskAction(task, "must_do", {value: true}))));
  }
  if (task.source !== "demo") actions.append(chatButton(task));
  panel.append(actions);
  return panel;
}

function toggleNote(task) {
  if (state.expanded.has(task.id)) {
    const input = document.querySelector(`[data-task-id="${task.id}"] .note-input`);
    if (input) {
      Promise.resolve((async () => {
        const result = await saveNote(task, input.value, {reload: false});
        if (result === "failed") {
          state.expanded.add(task.id);
          input.focus();
          return;
        }
        state.expanded.delete(task.id);
        state.drafts.delete(task.id);
        state.refocus = {taskId: task.id, selector: ".task-title-button"};
        renderAll();
      })());
      return;
    }
    state.expanded.delete(task.id);
    renderAll();
    return;
  }
  state.expanded.add(task.id);
  renderAll();
  const input = document.querySelector(`[data-task-id="${task.id}"] .note-input`);
  if (input && !state.dragging) input.focus();
}

function taskRow(task, options = {}) {
  const row = makeElement("div", "task-row");
  row.dataset.taskId = String(task.id);
  row.dataset.title = task.title;
  if (options.sortable) {
    const handle = makeElement("button", "drag-handle");
    handle.type = "button";
    handle.tabIndex = -1;
    handle.title = "Drag to reorder. Alt plus Up or Down arrow also moves it.";
    handle.setAttribute("aria-label", `Reorder ${task.title}. Alt plus Up or Down arrow moves it.`);
    handle.append(gripIcon());
    row.append(handle);
  }
  const main = makeElement("div", options.complete ? "task-main has-ring" : "task-main");
  const line = makeElement("div", "task-line");
  if (options.complete) {
    const complete = makeElement("button", "complete-button");
    complete.type = "button";
    complete.setAttribute("aria-label", `Complete ${task.title}`);
    const ring = makeElement("span", "complete-ring");
    ring.append(checkIcon());
    complete.append(ring);
    complete.addEventListener("click", (event) => {
      const host = event.currentTarget.closest(".task-row") || event.currentTarget.closest("li") || row;
      beginComplete(task, host);
    });
    line.append(complete);
  }
  const expanded = state.expanded.has(task.id);
  const title = makeElement("button", "task-title-button");
  title.type = "button";
  title.setAttribute("aria-expanded", String(expanded));
  const parts = titleParts(task.title);
  const label = parts.tag ? `${parts.tag} ${parts.text}` : task.title;
  title.setAttribute("aria-label", task.notes ? `${label}, has a note` : label);
  title.append(ownerTag(parts.tag));
  title.append(makeElement("span", "task-title", parts.text));
  title.addEventListener("mousedown", (event) => {
    if (state.expanded.has(task.id)) event.preventDefault();
  });
  title.addEventListener("click", () => toggleNote(task));
  line.append(title);
  const more = makeElement("button", "task-more");
  more.type = "button";
  more.setAttribute("aria-expanded", String(expanded));
  more.setAttribute("aria-label", "Details and actions for " + label);
  more.append(svgIcon([5, 12, 19].map(cx => svgEl("circle", {cx, cy: 12, r: 1.8})), {fill: "currentColor"}));
  more.addEventListener("mousedown", event => event.preventDefault());
  more.addEventListener("click", () => toggleNote(task));
  line.append(more);
  main.append(line);
  const details = makeElement("div", "task-details");
  const targetSlot = state.plan && state.plan.targets ? state.plan.targets[String(task.id)] : null;
  if (targetSlot && (expanded || !options.number)) addBadge(details, `Target ${targetSlot}`, "badge target-badge");
  if (task.due_date) {
    const due = task.due_date === state.today.date ? "Due today" : "Due " + prettyDate(task.due_date);
    addBadge(details, due, "badge due-badge");
  }
  if (task.rollover_count >= 3) addBadge(details, `rolled ${task.rollover_count}x`, "badge stale-badge");
  if (task.wanted_must_do) addBadge(details, "wanted must-do", "badge wanted-badge");
  if (details.childElementCount) main.append(details);
  if (expanded) {
    main.append(notePanel(task, options));
  } else if (task.notes && !options.number) {
    title.append(svgIcon([svgEl("path", {d: "M5 3h14v12l-6 6H5z M13 21v-6h6 M9 8h6 M9 12h3"})],
      {class: "note-glyph", stroke: "currentColor", "stroke-width": 1.8, fill: "none"}));
  }
  row.append(main);

  const actions = makeElement("div", "task-actions");
  if (task.rollover_count >= 3 && !options.today) {
    actions.append(actionButton("Do today", () => taskAction(task, "today")));
    actions.append(actionButton("Later", () => taskAction(task, "later")));
    actions.append(actionButton("Drop", () => taskAction(task, "drop")));
  }
  if (task.wanted_must_do) {
    actions.append(actionButton("Make must-do", () => taskAction(task, "must_do", {value: true})));
  }
  if (options.unflag) {
    actions.append(actionButton("Remove must-do", () => taskAction(task, "must_do", {value: false})));
  }
  if (options.today) actions.append(actionButton("Today", () => taskAction(task, "today")));
  if (options.drop) actions.append(actionButton("Drop", () => taskAction(task, "drop")));
  if (actions.childElementCount && !expanded) row.append(actions);
  return row;
}

function renderHeader(data) {
  const header = data.header;
  renderPlanTab();
  const closed = header.must_closed_today ?? header.must_done ?? 0;
  const total = closed + data.must_dos.length;
  const percent = total ? Math.round(100 * closed / total) : 0;
  byId("focus-value").textContent = percent + "%";
  byId("focus-arc").setAttribute("stroke-dashoffset", String(100 - percent));
  byId("results-heading").textContent = total ? `${closed} of ${total} complete` : "Set your must-dos";
  byId("must-empty").textContent = `Choose up to ${data.must_do_cap} must-dos for today.`;
  const yesterday = byId("yesterday-line");
  const bits = [];
  if (header.yesterday_total > 0) bits.push(`Yesterday ${header.yesterday_done} of ${header.yesterday_total}.`);
  if (header.streak > 0) bits.push(`Streak ${header.streak}.`);
  yesterday.textContent = bits.join(" ");
  yesterday.hidden = bits.length === 0;
}

function renderMustDos(data) {
  const list = byId("must-list");
  list.replaceChildren();
  data.must_dos.forEach((task, index) => {
    const item = makeElement("li", "must-item");
    item.dataset.taskId = String(task.id);
    item.dataset.title = task.title;
    item.append(taskRow(task, {complete: true, number: index + 1, unflag: data.over_cap > 0, sortable: true}));
    list.append(item);
  });
  byId("must-empty").hidden = data.must_dos.length > 0 || data.overflow_must_dos.length > 0 || data.closed_today.some(task => task.must_do);

  const alert = byId("over-cap");
  const overflow = byId("overflow-list");
  overflow.replaceChildren();
  if (data.over_cap > 0) {
    alert.textContent = `${data.over_cap} must-dos rolled. Pick ${data.must_do_cap}.`;
    alert.hidden = false;
    data.overflow_must_dos.forEach((task) => {
      overflow.append(taskRow(task, {unflag: true}));
    });
  } else {
    alert.hidden = true;
  }

  const checkbox = byId("new-must");
  const full = data.must_open_count >= data.must_do_cap;
  checkbox.disabled = full;
  if (full) checkbox.checked = false;
  const capNote = byId("cap-note");
  capNote.textContent = "Must-dos are full. Close one to add another.";
  capNote.hidden = !full;
}

function renderClosed(items) {
  const section = byId("closed-section");
  const focus = byId("focus-done");
  focus.replaceChildren();
  const list = byId("closed-list");
  list.replaceChildren();
  items.forEach((task) => {
    const item = makeElement("div", "closed-item");
    item.dataset.taskId = String(task.id);
    const check = makeElement("span", "closed-check");
    check.setAttribute("aria-hidden", "true");
    const ring = makeElement("span", "complete-ring");
    ring.append(checkIcon());
    check.append(ring);
    item.append(check);
    const closedParts = titleParts(task.title);
    const closedTitle = makeElement("span", "closed-title");
    closedTitle.append(ownerTag(closedParts.tag));
    closedTitle.append(makeElement("span", "closed-title-text", closedParts.text));
    item.append(closedTitle);
    const reopen = actionButton("Reopen", () => taskAction(task, "reopen"));
    reopen.classList.add("reopen-button");
    reopen.title = "Reopen";
    reopen.setAttribute("aria-label", `Reopen ${task.title}`);
    item.append(reopen);
    item.append(makeElement("time", "closed-time", task.close_time));
    // Keep completed priorities visible in the same card while space permits.
    if (task.must_do && focus.childElementCount + state.today.must_dos.length < state.today.must_do_cap) {
      focus.append(item);
    } else list.append(item);
  });
  section.hidden = !list.childElementCount;
}

function renderOther(items) {
  const toggle = byId("other-toggle");
  const list = byId("other-list");
  const count = byId("other-count");
  const empty = byId("other-empty");
  toggle.replaceChildren();
  toggle.append(document.createTextNode("Up next"), chevronIcon());
  toggle.setAttribute("aria-expanded", String(state.otherOpen));
  if (count) count.textContent = String(items.length);
  list.hidden = !state.otherOpen;
  list.replaceChildren();
  let lastGroup = null;
  items.forEach((task) => {
    const group = (task.list_group || "").trim();
    if (group && group !== lastGroup) {
      const heading = makeElement("div", "list-group-heading");
      const label = makeElement("h3", "list-group-title", group);
      heading.append(label);
      list.append(heading);
    }
    lastGroup = group || lastGroup;
    list.append(taskRow(task, {complete: true, sortable: true}));
  });
  if (empty) empty.hidden = !(state.otherOpen && items.length === 0);
}

function renderQueues(data) {
  byId("later-toggle").textContent = `Later ${data.later_count}`;
  const unparsed = byId("unparsed-toggle");
  unparsed.textContent = `Unparsed notes: ${data.unparsed_count}`;
  unparsed.hidden = data.unparsed_count === 0;
  if (data.unparsed_count === 0) {
    state.unparsedOpen = false;
    byId("unparsed-panel").hidden = true;
  }
}

function renderCloseOut(data) {
  const line = byId("close-out");
  const open = data.must_open_count + data.other_today.length;
  if (data.now_hour >= 18 && open > 0) {
    line.textContent = `Close out: ${open} still open. Unfinished tasks roll to tomorrow.`;
    line.hidden = false;
  } else {
    line.hidden = true;
  }
}

function renderToday(data) {
  state.today = data;
  renderAll();
}

function captureFocus() {
  const active = document.activeElement;
  if (!active || active === document.body || active === document.documentElement) return null;
  if (active.classList.contains("toast-undo") || active.classList.contains("note-input")) return null;
  const row = active.closest("[data-task-id]");
  if (!row) return active.id ? {id: active.id} : null;
  const token = ["complete-button", "task-title-button", "task-more", "drag-handle", "reopen-button", "chat-button", "small-action"]
    .find((name) => active.classList.contains(name) || (active.closest && active.closest("." + name)));
  return {taskId: row.dataset.taskId, selector: token ? "." + token : ".task-title-button"};
}

function restoreFocus(target) {
  if (!target) return;
  let node = null;
  if (target.id) node = byId(target.id);
  if (!node && target.taskId) {
    node = document.querySelector(`[data-task-id="${target.taskId}"] ${target.selector || ".task-title-button"}`);
  }
  if (!node && target.taskId) {
    const row = document.querySelector(`[data-task-id="${target.taskId}"]`);
    node = row?.querySelector(".reopen-button, .complete-button, .task-title-button");
  }
  if (!node && target.fallback) node = document.querySelector(target.fallback);
  if (node && typeof node.focus === "function") node.focus({preventScroll: true});
}

function liveNoteEditor() {
  const active = document.activeElement;
  if (!active || !active.classList.contains("note-input")) return null;
  const row = active.closest("[data-task-id]");
  if (!row) return null;
  const id = Number(row.dataset.taskId);
  if (!state.expanded.has(id)) return null;
  return active;
}

function renderAll() {
  const data = state.today;
  if (!data) return;
  if (state.pointerDown || state.dragging || liveNoteEditor()) {
    state.queuedRender = true;
    return;
  }
  const focus = state.refocus || captureFocus();
  state.refocus = null;
  renderHeader(data);
  renderMustDos(data);
  renderClosed(data.closed_today);
  renderOther(data.other_today);
  renderQueues(data);
  renderCloseOut(data);
  if (state.laterOpen && state.laterTasks) renderLater(state.laterTasks);
  restoreFocus(focus);
}

function flushRender() {
  if (!state.queuedRender || state.pointerDown) return;
  state.queuedRender = false;
  renderAll();
}

let planMarksOff = false;
// A page opened before the planner flag was turned on asks again when it comes back to the front.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") {
    planMarksOff = false;
  }
});
async function loadPlanMarks() {
  // Planner is behind a flag; a 404 means it is off, so stop asking this session.
  // Any other failure keeps the last good value so the Plan link and badges don't flicker.
  if (planMarksOff) return null;
  try {
    return await request("/api/planner/marks");
  } catch (error) {
    if (error.status === 404) planMarksOff = true;
    return planMarksOff ? null : state.plan;
  }
}

// Plan links live in the shared top bar (rendered by the server, wired by nav.js).
// Today only tells the bar where the Plan tab should land right now.
function renderPlanTab() {
  const nav = window.gailNav;
  if (!nav || typeof nav.setTab !== "function") return;
  if (!state.plan) {
    nav.setTab("plan", {href: "/plan", due: false, title: ""});
    return;
  }
  // Morning: invite the guided plan until it is done or closed today. Evening: point at the reflection.
  const hour = typeof state.plan.hour === "number" ? state.plan.hour : new Date().getHours();
  let closedToday = false;
  try { closedToday = localStorage.getItem("gail-morning-closed") === state.plan.today; } catch (error) { closedToday = false; }
  const due = !state.plan.morning_done && !closedToday && hour < 14;
  const evening = hour >= 17;
  nav.setTab("plan", {
    href: due ? "/plan#morning" : (evening ? "/plan#reflect" : "/plan#today"),
    due,
    title: due ? "Plan your day" : (evening ? "Reflect" : ""),
  });
}

async function loadToday(options = {}) {
  try {
    const [data, plan] = await Promise.all([request("/api/today"), loadPlanMarks()]);
    const raw = JSON.stringify(data) + JSON.stringify(plan);
    if (raw === state.lastTodayJson && state.today) {
      state.refocus = null;
      return;
    }
    state.lastTodayJson = raw;
    state.plan = plan;
    renderToday(data);
  } catch (error) {
    state.refocus = null;
    const line = byId("results-heading");
    if (line && !state.today) line.textContent = "Can't reach the list.";
    if (!options.quiet) showToast(error.message || "Can't reach the list.", true);
  }
}

function renderLater(tasks) {
  const list = byId("later-list");
  list.replaceChildren();
  if (!tasks.length) list.append(makeElement("p", "empty", "Nothing parked."));
  tasks.forEach((task) => list.append(taskRow(task, {today: true, drop: true, sortable: true})));
}

async function loadLater() {
  try {
    const data = await request("/api/later");
    state.laterTasks = data.tasks;
    renderLater(data.tasks);
  } catch (error) {
    showToast("Could not load Later.", true);
  }
}

function unparsedCard(item) {
  const card = makeElement("article", "unparsed-card");
  card.append(makeElement("h3", "unparsed-file", item.filename));
  card.append(makeElement("pre", "raw-notes", item.raw_text));
  const label = makeElement("label", "resolve-label", "Task titles, one per line");
  const textarea = makeElement("textarea", "resolve-input");
  textarea.rows = 4;
  label.append(textarea);
  card.append(label);
  const actions = makeElement("div", "resolve-actions");
  actions.append(actionButton("Create tasks", async () => {
    const titles = textarea.value.split("\n").map((value) => value.trim()).filter(Boolean);
    if (!titles.length) {
      showToast("Type at least one task title.", true);
      return;
    }
    if (await mutate(`/api/unparsed/${item.id}/resolve`, {titles})) await loadUnparsed();
  }));
  actions.append(actionButton("Dismiss", async () => {
    if (await mutate(`/api/unparsed/${item.id}/dismiss`)) await loadUnparsed();
  }));
  card.append(actions);
  return card;
}

async function loadUnparsed() {
  try {
    const data = await request("/api/unparsed");
    const list = byId("unparsed-list");
    list.replaceChildren();
    if (!data.items.length) list.append(makeElement("p", "empty", "No notes need review."));
    data.items.forEach((item) => list.append(unparsedCard(item)));
  } catch (error) {
    showToast("Could not load unparsed notes.", true);
  }
}

const newDialog = byId("new-dialog");
function startTask() {
  byId("new-error").textContent = "";
  newDialog.showModal();
  byId("new-task").focus();
}
byId("new-button").addEventListener("click", startTask);
byId("new-cancel").addEventListener("click", () => newDialog.close());
newDialog.addEventListener("click", event => {
  if (event.target !== newDialog) return;
  const bounds = newDialog.getBoundingClientRect();
  if (event.clientY < bounds.top || event.clientY > bounds.bottom ||
      event.clientX < bounds.left || event.clientX > bounds.right) newDialog.close();
});

byId("add-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = byId("add-form");
  if (form.dataset.busy === "1") return;
  const input = byId("new-task");
  const title = input.value.trim();
  if (!title) return;
  const mustDo = byId("new-must").checked;
  form.dataset.busy = "1";
  try {
    await request("/api/tasks", {method: "POST", body: {title, must_do: mustDo}});
    input.value = "";
    byId("new-must").checked = false;
    newDialog.close();
    await loadToday();
  } catch (error) {
    if (error.status === 409) {
      input.value = "";
      newDialog.close();
      showToast("Saved as a normal today item. Close one to add.", true);
      await loadToday();
    } else {
      byId("new-error").textContent = error.message || "Could not add the task.";
    }
  } finally {
    delete form.dataset.busy;
  }
});

byId("other-toggle").addEventListener("click", () => {
  state.otherOpen = !state.otherOpen;
  if (state.today) renderOther(state.today.other_today);
});

byId("later-toggle").addEventListener("click", async () => {
  state.laterOpen = !state.laterOpen;
  byId("later-panel").hidden = !state.laterOpen;
  byId("later-toggle").setAttribute("aria-expanded", String(state.laterOpen));
  if (state.laterOpen) await loadLater();
});

byId("unparsed-toggle").addEventListener("click", async () => {
  state.unparsedOpen = !state.unparsedOpen;
  byId("unparsed-panel").hidden = !state.unparsedOpen;
  byId("unparsed-toggle").setAttribute("aria-expanded", String(state.unparsedOpen));
  if (state.unparsedOpen) await loadUnparsed();
});

document.querySelectorAll("[data-close]").forEach((button) => {
  button.addEventListener("click", () => {
    const panel = button.getAttribute("data-close");
    byId(panel).hidden = true;
    if (panel === "later-panel") {
      state.laterOpen = false;
      byId("later-toggle").setAttribute("aria-expanded", "false");
    }
    if (panel === "unparsed-panel") {
      state.unparsedOpen = false;
      byId("unparsed-toggle").setAttribute("aria-expanded", "false");
    }
  });
});

document.addEventListener("keydown", (event) => {
  if (event.repeat) return;
  if (event.metaKey || event.ctrlKey || event.altKey) return;
  if (copyModalOpen() || newDialog.open) return;
  const key = (event.key || "").toLowerCase();
  const active = document.activeElement;
  const typing = active && ["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName);
  if (key === "u" && !typing && state.pendingUndo) {
    event.preventDefault();
    performUndo();
    return;
  }
  if (key === "n" && !typing) {
    event.preventDefault();
    startTask();
    return;
  }
  if (["1", "2", "3"].includes(event.key) && !typing) {
    const index = Number(event.key) - 1;
    const buttons = byId("must-list").querySelectorAll(".complete-button");
    if (buttons[index]) {
      event.preventDefault();
      buttons[index].click();
    }
  }
});

function sortableUnits(container) {
  return Array.from(container.children).filter((node) => node.dataset && node.dataset.taskId);
}

function currentOrder(container) {
  return sortableUnits(container).map((node) => Number(node.dataset.taskId));
}

function moveWithFlip(container, node, beforeNode) {
  const siblings = Array.from(container.children).filter((child) => child !== node);
  const before = new Map(siblings.map((child) => [child, child.getBoundingClientRect().top]));
  container.insertBefore(node, beforeNode);
  siblings.forEach((child) => {
    const delta = before.get(child) - child.getBoundingClientRect().top;
    if (!delta) return;
    child.style.transition = "none";
    child.style.transform = `translateY(${delta}px)`;
    void child.offsetHeight;
    child.style.transition = "transform 160ms ease";
    child.style.transform = "";
    window.setTimeout(() => { child.style.transition = ""; }, 220);
  });
}

async function saveOrder(container, movedId) {
  try {
    await request("/api/tasks/reorder", {method: "POST", body: {ids: currentOrder(container)}});
    state.refocus = {taskId: movedId, selector: ".task-title-button"};
    await loadToday();
    if (state.laterOpen) await loadLater();
  } catch (error) {
    showToast(error.message || "Could not save the order.", true);
    renderAll();
    if (state.laterOpen) await loadLater();
  }
}

function makeSortable(container) {
  container.addEventListener("pointerdown", (event) => {
    const handle = event.target.closest(".drag-handle");
    if (!handle || event.button !== 0 || state.dragging) return;
      let dragged = handle;
    while (dragged && dragged.parentElement !== container) dragged = dragged.parentElement;
    if (!dragged || !dragged.dataset.taskId) return;
    event.preventDefault();
    startDrag(container, dragged, event);
  });
  container.addEventListener("keydown", (event) => {
    if (!event.altKey || !["ArrowUp", "ArrowDown"].includes(event.key)) return;
    const active = event.target;
    if (active && ["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName)) return;
    const row = active.closest && active.closest("[data-task-id]");
    if (!row) return;
    event.preventDefault();
    let unit = row;
    while (unit && unit.parentElement !== container) unit = unit.parentElement;
    if (!unit) return;
    const units = sortableUnits(container);
    const index = units.indexOf(unit);
    const target = event.key === "ArrowUp" ? units[index - 1] : units[index + 1];
    if (!target) {
      announce(event.key === "ArrowUp" ? "Already first." : "Already last.");
      return;
    }
    if (event.key === "ArrowUp") moveWithFlip(container, unit, target);
    else moveWithFlip(container, unit, target.nextSibling);
    const title = unit.querySelector(".task-title-button");
    if (title) title.focus();
    const position = sortableUnits(container).indexOf(unit) + 1;
    announce(`${unit.dataset.title} moved to position ${position} of ${units.length}.`);
    window.clearTimeout(container._orderTimer);
    container._orderTimer = window.setTimeout(() => saveOrder(container, Number(unit.dataset.taskId)), 500);
  });
}

function startDrag(container, item, event) {
  state.dragging = true;
  const rect = item.getBoundingClientRect();
  const placeholder = makeElement(container.tagName === "OL" ? "li" : "div", "drop-placeholder");
  placeholder.style.height = `${rect.height}px`;
  const originalNext = item.nextSibling;
  container.insertBefore(placeholder, item);
  const offsetY = event.clientY - rect.top;
  item.classList.add("dragging");
  item.style.position = "fixed";
  item.style.left = `${rect.left}px`;
  item.style.top = `${rect.top}px`;
  item.style.width = `${rect.width}px`;
  item.style.zIndex = "20";
  item.style.pointerEvents = "none";
  document.body.classList.add("is-dragging");
  announce(`Dragging ${item.dataset.title}.`);

  const place = (clientY) => {
    const others = Array.from(container.children).filter((child) => child !== item && child !== placeholder);
    let beforeNode = null;
    for (const child of others) {
      const box = child.getBoundingClientRect();
      if (clientY < box.top + box.height / 2) {
        beforeNode = child;
        break;
      }
    }
    if (beforeNode === placeholder.nextSibling || (beforeNode === null && placeholder.nextSibling === null)) return;
    moveWithFlip(container, placeholder, beforeNode);
  };

  const onMove = (moveEvent) => {
    item.style.top = `${moveEvent.clientY - offsetY}px`;
    const edge = 60;
    if (moveEvent.clientY < edge) window.scrollBy(0, -14);
    else if (moveEvent.clientY > window.innerHeight - edge) window.scrollBy(0, 14);
    place(moveEvent.clientY);
  };

  const cleanup = () => {
    document.removeEventListener("pointermove", onMove);
    document.removeEventListener("pointerup", onUp);
    document.removeEventListener("pointercancel", onCancel);
    document.removeEventListener("keydown", onKey, true);
    window.removeEventListener("blur", onCancel);
    document.body.classList.remove("is-dragging");
  };

  const settle = (save) => {
    const target = placeholder.getBoundingClientRect();
    item.style.transition = "top 140ms ease, left 140ms ease";
    item.style.top = `${target.top}px`;
    item.style.left = `${target.left}px`;
    window.setTimeout(() => {
      ["position", "left", "top", "width", "zIndex", "pointerEvents", "transition"].forEach((name) => {
        item.style[name] = "";
      });
      item.classList.remove("dragging");
      placeholder.replaceWith(item);
      state.dragging = false;
      if (save) {
        const position = sortableUnits(container).indexOf(item) + 1;
        announce(`${item.dataset.title} dropped at position ${position}.`);
        saveOrder(container, Number(item.dataset.taskId));
      } else {
        flushRender();
      }
    }, 160);
  };

  const onUp = () => {
    cleanup();
    settle(true);
  };

  const onCancel = () => {
    cleanup();
    container.insertBefore(placeholder, originalNext);
    settle(false);
  };

  const onKey = (keyEvent) => {
    if (keyEvent.key !== "Escape") return;
    keyEvent.preventDefault();
    keyEvent.stopPropagation();
    cleanup();
    container.insertBefore(placeholder, originalNext);
    settle(false);
  };

  document.addEventListener("pointermove", onMove);
  document.addEventListener("pointerup", onUp);
  document.addEventListener("pointercancel", onCancel);
  document.addEventListener("keydown", onKey, true);
  window.addEventListener("blur", onCancel);
}

["must-list", "other-list", "later-list"].forEach((id) => makeSortable(byId(id)));

document.addEventListener("pointerdown", () => { state.pointerDown = true; }, true);
document.addEventListener("pointerup", () => {
  state.pointerDown = false;
  window.setTimeout(flushRender, 0);
}, true);
document.addEventListener("pointercancel", () => {
  state.pointerDown = false;
  window.setTimeout(flushRender, 0);
}, true);
document.addEventListener("contextmenu", () => {
  state.pointerDown = false;
  window.setTimeout(flushRender, 0);
}, true);
window.addEventListener("blur", () => {
  state.pointerDown = false;
  window.setTimeout(flushRender, 0);
});

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible") return;
  if (state.dragging || state.completing.size || copyModalOpen() || liveNoteEditor()) return;
  loadToday({quiet: true});
});

loadToday();
window.setInterval(() => {
  if (document.hidden) return;
  if (state.dragging || state.completing.size || copyModalOpen() || liveNoteEditor()) return;
  const active = document.activeElement;
  if (active && active.closest && active.closest("textarea, .copy-modal, .note-panel")) return;
  loadToday({quiet: true});
}, 60000);
