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
  renaming: null,
  subtaskCache: new Map(),
  subtaskHideCompleted: false,
  subtaskEditingTitle: null,
  subtaskFieldEditing: null,
  sortMode: "priority",
  categoryFilter: "",
  categories: [],
  groupEditing: null,
  search: {query: "", results: [], activeIndex: -1, open: false, loading: false, error: null, requestId: 0},
};

// Up next sort/group mode (By Priority / By Category). Falls back to "priority" on missing,
// invalid, or blocked storage, and a bad value never overwrites a previously-stored good one.
const UPNEXT_SORT_KEY = "gai-upnext-sort";
const UPNEXT_SORT_MODES = ["priority", "category"];

function loadUpnextSortMode() {
  try {
    const value = localStorage.getItem(UPNEXT_SORT_KEY);
    return UPNEXT_SORT_MODES.includes(value) ? value : "priority";
  } catch (error) {
    return "priority";
  }
}

function saveUpnextSortMode(mode) {
  if (!UPNEXT_SORT_MODES.includes(mode)) return;
  try {
    localStorage.setItem(UPNEXT_SORT_KEY, mode);
  } catch (error) {
    // localStorage unavailable (e.g. private mode): the choice just won't persist.
  }
}

state.sortMode = loadUpnextSortMode();

// Pure helpers for category grouping and filtering (no DOM): kept separate from rendering
// so the "By Category" grouping rule is easy to read on its own.
function normalizeGroup(task) {
  return task && task.list_group ? String(task.list_group).trim() : "";
}

// One bucket per category, Uncategorized first, the rest A to Z case-insensitively. Items
// keep the relative order they arrive in (already sort_order ascending from the server), so
// grouping never reshuffles the within-category priority order, it only adds headings.
function groupUpnextItems(items) {
  const buckets = new Map();
  (items || []).forEach((task) => {
    const key = normalizeGroup(task);
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push(task);
  });
  const keys = Array.from(buckets.keys()).sort((a, b) => {
    if (a === "" || b === "") return a === b ? 0 : a === "" ? -1 : 1;
    return a.localeCompare(b, "en", {numeric: true, sensitivity: "base"});
  });
  return keys.map((key) => ({key, label: key || "Uncategorized", items: buckets.get(key)}));
}

// filter is "" (all), "__none__" (uncategorized only), or an exact category name.
function filterUpnextItems(items, filter) {
  if (!filter) return items || [];
  if (filter === "__none__") return (items || []).filter((task) => !normalizeGroup(task));
  return (items || []).filter((task) => normalizeGroup(task) === filter);
}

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

function easternFull(isoTimestamp) {
  const date = new Date(isoTimestamp);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("en-US", {
    weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  });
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
  actions.append(actionButton("Rename", afterSave(() => { startRename(task); return true; })));
  actions.append(actionButton(
    task.list_group ? `Category: ${task.list_group}` : "Category",
    afterSave(() => { toggleGroup(task); return true; }),
  ));
  if (task.source !== "demo") actions.append(chatButton(task));
  panel.append(actions);
  if (state.groupEditing === task.id) panel.append(groupEditor(task));
  panel.append(subtasksSection(task));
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

function startRename(task) {
  if (state.dragging) return;
  state.renaming = task.id;
  renderAll();
  const input = document.querySelector(`[data-task-id="${task.id}"] .title-input`);
  if (input) {
    input.focus();
    input.select();
  } else {
    state.renaming = null;
  }
}

// Click a name to edit it in place. A stored owner prefix (for example "[Home] ") is
// kept by the server and shown as the quiet tag beside the input, not repeated in it.
function titleEditor(task, parts) {
  const wrap = makeElement("div", "title-edit");
  wrap.append(ownerTag(parts.tag));
  const input = makeElement("input", "title-input");
  input.type = "text";
  input.value = parts.text;
  input.maxLength = 200;
  input.autocomplete = "off";
  input.setAttribute("aria-label", `Task name. Enter saves, Escape cancels. ${parts.text}`);
  let closed = false;
  const finish = async (save) => {
    if (closed) return;
    closed = true;
    state.renaming = null;
    const next = input.value.trim().replace(/\s+/g, " ");
    state.refocus = {taskId: task.id, selector: ".task-title-button"};
    if (!save || !next || next === parts.text) {
      renderAll();
      return;
    }
    const ok = await mutate(`/api/tasks/${task.id}/rename`, {title: next}, {title: task.title});
    if (!ok) renderAll();
  };
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      finish(true);
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      finish(false);
    }
  });
  input.addEventListener("blur", () => finish(true));
  wrap.append(input);
  return wrap;
}

// Category picker for one existing task, opened from the note panel's "Category" action.
// A text input (sharing the add-task category datalist so existing categories are offered),
// Save, an optional Clear, and Cancel.
function groupEditor(task) {
  const box = makeElement("div", "group-editor");
  const label = makeElement("label", "group-editor-label", "Category");
  const input = makeElement("input", "group-input");
  input.type = "text";
  input.maxLength = 80;
  input.autocomplete = "off";
  input.setAttribute("list", "category-options");
  input.value = task.list_group || "";
  input.id = `group-input-${task.id}`;
  label.htmlFor = input.id;
  const close = () => {
    state.groupEditing = null;
    state.refocus = {taskId: task.id, selector: ".task-more"};
  };
  const save = async (value) => {
    const next = value.trim();
    close();
    if ((next || null) === (task.list_group || null)) {
      renderAll();
      return;
    }
    const ok = await mutate(`/api/tasks/${task.id}/group`, {list_group: next || null}, {title: task.title});
    if (ok) await loadCategories();
    else renderAll();
  };
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      save(input.value);
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close();
      renderAll();
    }
  });
  box.append(label, input);
  const saveButton = actionButton("Save", () => save(input.value));
  box.append(saveButton);
  if (task.list_group) box.append(actionButton("Clear", () => save("")));
  box.append(actionButton("Cancel", () => { close(); renderAll(); }));
  return box;
}

function toggleGroup(task) {
  const opening = state.groupEditing !== task.id;
  state.groupEditing = opening ? task.id : null;
  state.refocus = opening
    ? {taskId: task.id, selector: ".group-input"}
    : {taskId: task.id, selector: ".task-more"};
  renderAll();
  if (opening) {
    const input = document.querySelector(`[data-task-id="${task.id}"] .group-input`);
    if (input) input.focus();
  }
}

// ---------- Subtasks ----------

function subtaskCacheFor(taskId) {
  return state.subtaskCache.get(taskId) || null;
}

async function loadSubtasks(taskId) {
  try {
    const data = await request(`/api/tasks/${taskId}/subtasks`);
    state.subtaskCache.set(taskId, {subtasks: data.subtasks, total: data.total, done: data.done});
  } catch (error) {
    state.subtaskCache.set(taskId, {subtasks: [], total: 0, done: 0, error: true});
  }
  renderAll();
}

function ensureSubtasksLoaded(taskId) {
  if (!state.subtaskCache.has(taskId)) {
    state.subtaskCache.set(taskId, {subtasks: [], total: 0, done: 0, loading: true});
    loadSubtasks(taskId);
  }
}

function setSubtaskHideCompleted(value) {
  state.subtaskHideCompleted = value;
  try {
    localStorage.setItem("gai-subtasks-hide-completed", value ? "1" : "0");
  } catch (error) {
    // Ignore storage failures (private browsing, quota).
  }
}
try {
  state.subtaskHideCompleted = localStorage.getItem("gai-subtasks-hide-completed") === "1";
} catch (error) {
  state.subtaskHideCompleted = false;
}

async function updateSubtask(task, sub, patch) {
  try {
    await request(`/api/subtasks/${sub.id}/update`, {method: "POST", body: patch});
  } catch (error) {
    showToast(error.message || "Could not update the subtask.", true);
  }
  await loadSubtasks(task.id);
}

async function moveSubtask(task, sub, direction) {
  const cache = subtaskCacheFor(task.id);
  if (!cache) return;
  const ids = cache.subtasks.map((item) => item.id);
  const index = ids.indexOf(sub.id);
  const target = index + direction;
  if (target < 0 || target >= ids.length) return;
  const reordered = ids.slice();
  [reordered[index], reordered[target]] = [reordered[target], reordered[index]];
  try {
    await request(`/api/tasks/${task.id}/subtasks/reorder`, {method: "POST", body: {ids: reordered}});
  } catch (error) {
    showToast(error.message || "Could not reorder subtasks.", true);
  }
  await loadSubtasks(task.id);
}

async function promoteSubtask(task, sub) {
  try {
    await request(`/api/subtasks/${sub.id}/promote`, {method: "POST", body: {}});
    showToast(`Promoted to a task: ${displayTitle(sub.title)}`, false, 3000);
  } catch (error) {
    showToast(error.message || "Could not promote the subtask.", true);
  }
  await loadSubtasks(task.id);
  await loadToday();
}

function showSubtaskUndoToast(message, onUndo) {
  const toast = byId("toast");
  toast.replaceChildren();
  toast.classList.remove("error");
  toast.append(makeElement("span", "toast-text", message));
  const button = makeElement("button", "toast-undo", "Undo");
  button.type = "button";
  button.addEventListener("click", async () => {
    window.clearTimeout(showToast.timer);
    toast.hidden = true;
    await onUndo();
  });
  toast.append(button);
  toast.hidden = false;
  announce(`${message}. Undo available.`);
  window.clearTimeout(showToast.timer);
  showToast.timer = window.setTimeout(() => { toast.hidden = true; }, 6000);
}

async function deleteSubtaskWithUndo(task, sub) {
  try {
    await request(`/api/subtasks/${sub.id}/delete`, {method: "POST", body: {}});
  } catch (error) {
    showToast(error.message || "Could not delete the subtask.", true);
    return;
  }
  await loadSubtasks(task.id);
  showSubtaskUndoToast(`Deleted: ${displayTitle(sub.title)}`, async () => {
    try {
      await request(`/api/subtasks/${sub.id}/restore`, {method: "POST", body: {}});
    } catch (error) {
      showToast(error.message || "Could not restore the subtask.", true);
      return;
    }
    await loadSubtasks(task.id);
  });
}

function subtaskTitleField(task, sub) {
  if (state.subtaskEditingTitle === sub.id) {
    const input = makeElement("input", "subtask-title-input");
    input.type = "text";
    input.value = sub.title;
    input.maxLength = 200;
    input.setAttribute("aria-label", `Subtask name. Enter saves, Escape cancels. ${sub.title}`);
    let closed = false;
    const finish = (save) => {
      if (closed) return;
      closed = true;
      state.subtaskEditingTitle = null;
      const next = input.value.trim().replace(/\s+/g, " ");
      if (save && next && next !== sub.title) {
        updateSubtask(task, sub, {title: next});
      } else {
        renderAll();
      }
    };
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        finish(true);
      } else if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        finish(false);
      }
    });
    input.addEventListener("blur", () => finish(true));
    window.setTimeout(() => { input.focus(); input.select(); }, 0);
    return input;
  }
  const button = makeElement("button", "subtask-title-button");
  button.type = "button";
  button.append(makeElement("span", sub.done ? "subtask-title is-done" : "subtask-title", sub.title));
  button.addEventListener("click", () => {
    state.subtaskEditingTitle = sub.id;
    renderAll();
  });
  return button;
}

function subtaskMetaLine(sub) {
  const bits = [];
  if (sub.owner) bits.push(sub.owner);
  if (sub.due_date) bits.push(`Due ${prettyDate(sub.due_date)}`);
  if (!bits.length) return null;
  return makeElement("span", "subtask-meta", bits.join(" · "));
}

function subtaskRow(task, sub, fullList, index) {
  const row = makeElement("div", sub.done ? "subtask-row is-done" : "subtask-row");
  row.dataset.subtaskId = String(sub.id);
  const line = makeElement("div", "subtask-line");
  const toggle = makeElement("button", "subtask-check");
  toggle.type = "button";
  toggle.setAttribute("aria-label", sub.done ? `Mark ${sub.title} not done` : `Mark ${sub.title} done`);
  toggle.append(checkIcon());
  toggle.addEventListener("click", () => updateSubtask(task, sub, {done: !sub.done}));
  line.append(toggle);
  const titleWrap = makeElement("div", "subtask-title-wrap");
  titleWrap.append(subtaskTitleField(task, sub));
  const meta = subtaskMetaLine(sub);
  if (meta) titleWrap.append(meta);
  line.append(titleWrap);
  const more = makeElement("button", "subtask-more");
  more.type = "button";
  more.title = "More actions";
  more.setAttribute("aria-label", `More actions for ${sub.title}`);
  more.append(svgIcon([5, 12, 19].map((cx) => svgEl("circle", {cx, cy: 12, r: 1.6})), {fill: "currentColor"}));
  const open = state.subtaskFieldEditing === sub.id;
  more.setAttribute("aria-expanded", String(open));
  more.addEventListener("click", () => {
    state.subtaskFieldEditing = open ? null : sub.id;
    renderAll();
  });
  line.append(more);
  row.append(line);
  if (open) {
    const actions = makeElement("div", "task-actions");
    actions.append(actionButton("Move up", () => moveSubtask(task, sub, -1)));
    actions.append(actionButton("Move down", () => moveSubtask(task, sub, 1)));
    const ownerInput = makeElement("input", "subtask-owner-input");
    ownerInput.type = "text";
    ownerInput.placeholder = "Owner";
    ownerInput.value = sub.owner || "";
    ownerInput.maxLength = 80;
    ownerInput.setAttribute("aria-label", `Owner for ${sub.title}`);
    ownerInput.addEventListener("change", () => updateSubtask(task, sub, {owner: ownerInput.value.trim() || null}));
    row.append(ownerInput);
    const dueInput = makeElement("input", "subtask-due-input");
    dueInput.type = "date";
    dueInput.value = sub.due_date || "";
    dueInput.setAttribute("aria-label", `Due date for ${sub.title}`);
    dueInput.addEventListener("change", () => updateSubtask(task, sub, {due_date: dueInput.value || null}));
    row.append(dueInput);
    const notesInput = makeElement("textarea", "subtask-notes-input");
    notesInput.rows = 2;
    notesInput.placeholder = "Notes for this subtask";
    notesInput.value = sub.notes || "";
    notesInput.setAttribute("aria-label", `Notes for ${sub.title}`);
    notesInput.addEventListener("change", () => updateSubtask(task, sub, {notes: notesInput.value.trim() || null}));
    row.append(notesInput);
    actions.append(actionButton("Promote to task", () => promoteSubtask(task, sub)));
    actions.append(actionButton("Delete", () => deleteSubtaskWithUndo(task, sub)));
    row.append(actions);
  }
  return row;
}

function subtaskAddRow(task) {
  const wrap = makeElement("div", "subtask-add-row");
  const input = makeElement("input", "subtask-add-input");
  input.type = "text";
  input.maxLength = 200;
  input.placeholder = "+ Add subtask";
  input.setAttribute("aria-label", `Add a subtask to ${task.title}`);
  input.addEventListener("keydown", async (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    const title = input.value.trim();
    if (!title) return;
    input.value = "";
    try {
      await request(`/api/tasks/${task.id}/subtasks`, {method: "POST", body: {title}});
    } catch (error) {
      showToast(error.message || "Could not add the subtask.", true);
    }
    await loadSubtasks(task.id);
    const fresh = document.querySelector(`[data-task-id="${task.id}"] .subtask-add-input`);
    if (fresh) fresh.focus();
  });
  wrap.append(input);
  return wrap;
}

function subtasksSection(task) {
  ensureSubtasksLoaded(task.id);
  const cache = subtaskCacheFor(task.id) || {subtasks: [], total: 0, done: 0, loading: true};
  const section = makeElement("div", "subtask-section");
  const header = makeElement("div", "subtask-section-head");
  header.append(makeElement("h3", "subtask-section-title", cache.total > 0 ? `Subtasks (${cache.total})` : "Subtasks"));
  if (cache.done > 0) {
    const toggle = makeElement("button", "subtask-hide-toggle", state.subtaskHideCompleted ? "Show completed" : "Hide completed");
    toggle.type = "button";
    toggle.addEventListener("click", () => {
      setSubtaskHideCompleted(!state.subtaskHideCompleted);
      renderAll();
    });
    header.append(toggle);
  }
  section.append(header);
  if (cache.loading) {
    section.append(makeElement("p", "subtask-empty", "Loading..."));
  } else if (cache.error) {
    section.append(makeElement("p", "subtask-empty", "Could not load subtasks."));
  } else {
    const list = makeElement("div", "subtask-list");
    const visible = state.subtaskHideCompleted ? cache.subtasks.filter((item) => !item.done) : cache.subtasks;
    visible.forEach((sub) => {
      const fullIndex = cache.subtasks.findIndex((item) => item.id === sub.id);
      list.append(subtaskRow(task, sub, cache.subtasks, fullIndex));
    });
    section.append(list);
    if (state.subtaskHideCompleted && cache.total > 0 && visible.length === 0) {
      section.append(makeElement("p", "subtask-empty", "All done."));
    }
  }
  section.append(subtaskAddRow(task));
  return section;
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
  const parts = titleParts(task.title);
  const label = parts.tag ? `${parts.tag} ${parts.text}` : task.title;
  if (state.renaming === task.id) {
    line.append(titleEditor(task, parts));
  } else {
    const title = makeElement("button", "task-title-button");
    title.type = "button";
    title.setAttribute("aria-expanded", String(expanded));
    title.setAttribute("aria-label", `${expanded ? "Hide" : "Show"} details for ${label}${task.notes ? ", has a note" : ""}. Double-click to rename.`);
    title.title = "Click for details. Double-click to rename.";
    title.append(ownerTag(parts.tag));
    title.append(makeElement("span", "task-title", parts.text));
    title.addEventListener("mousedown", (event) => {
      if (state.expanded.has(task.id)) event.preventDefault();
    });
    title.addEventListener("click", () => toggleNote(task));
    title.addEventListener("dblclick", (event) => {
      event.preventDefault();
      startRename(task);
    });
    line.append(title);
  }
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
  if (task.subtask_total) addBadge(details, `${task.subtask_done}/${task.subtask_total} subtasks`, "badge subtask-badge");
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
  const visible = filterUpnextItems(items, state.categoryFilter);
  if (state.sortMode === "category") {
    groupUpnextItems(visible).forEach((bucket) => {
      const heading = makeElement("div", "list-group-heading");
      heading.append(makeElement("h3", "list-group-title", bucket.label));
      list.append(heading);
      bucket.items.forEach((task) => list.append(taskRow(task, {complete: true, sortable: true})));
    });
  } else {
    let lastGroup = null;
    visible.forEach((task) => {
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
  }
  if (empty) empty.hidden = !(state.otherOpen && visible.length === 0);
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
  if (state.pointerDown || state.dragging || state.renaming !== null || state.subtaskEditingTitle !== null || liveNoteEditor()) {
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

async function loadCategories() {
  try {
    const data = await request("/api/categories");
    state.categories = data.categories || [];
  } catch (error) {
    // Keep showing the last known list rather than clearing it on a transient failure.
  }
  renderCategoryOptions();
  renderCategoryFilterOptions();
}

function renderCategoryOptions() {
  const list = byId("category-options");
  if (!list) return;
  list.replaceChildren();
  state.categories.forEach((name) => list.append(new Option(name, name)));
}

function renderCategoryFilterOptions() {
  const select = byId("category-filter");
  if (!select) return;
  const previous = select.value || state.categoryFilter;
  select.replaceChildren();
  select.append(new Option("All categories", ""));
  select.append(new Option("Uncategorized", "__none__"));
  state.categories.forEach((name) => select.append(new Option(name, name)));
  select.value = previous === "__none__" || state.categories.includes(previous) ? previous : "";
  state.categoryFilter = select.value;
}

function setUpnextSortMode(mode) {
  if (!UPNEXT_SORT_MODES.includes(mode) || state.sortMode === mode) return;
  state.sortMode = mode;
  saveUpnextSortMode(mode);
  byId("sort-priority").setAttribute("aria-pressed", String(mode === "priority"));
  byId("sort-category").setAttribute("aria-pressed", String(mode === "category"));
  if (state.today) renderOther(state.today.other_today);
}

const categoryDialog = byId("category-dialog");

function categoryRow(name) {
  const row = makeElement("div", "category-row");
  row.append(makeElement("span", "category-row-name", name));
  const input = makeElement("input", "category-row-input");
  input.type = "text";
  input.maxLength = 80;
  input.value = name;
  input.autocomplete = "off";
  input.setAttribute("aria-label", `Rename category ${name}`);
  const rename = async () => {
    byId("category-dialog-error").textContent = "";
    const next = input.value.trim();
    if (!next || next === name) {
      input.value = name;
      return;
    }
    try {
      await request("/api/categories/rename", {method: "POST", body: {from: name, to: next}});
      await loadCategories();
      renderCategoryManageList();
      await loadToday();
      if (state.laterOpen) await loadLater();
    } catch (error) {
      byId("category-dialog-error").textContent = error.message || "Could not rename that category.";
      input.value = name;
    }
  };
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      input.blur();
    }
  });
  input.addEventListener("blur", rename);
  row.append(input);
  return row;
}

function renderCategoryManageList() {
  const list = byId("category-list");
  list.replaceChildren();
  state.categories.forEach((name) => list.append(categoryRow(name)));
  byId("category-list-empty").hidden = state.categories.length > 0;
}

byId("manage-categories-button").addEventListener("click", async () => {
  byId("category-dialog-error").textContent = "";
  renderCategoryManageList();
  categoryDialog.showModal();
  await loadCategories();
  renderCategoryManageList();
});
byId("category-dialog-close").addEventListener("click", () => categoryDialog.close());
categoryDialog.addEventListener("click", event => {
  if (event.target !== categoryDialog) return;
  const bounds = categoryDialog.getBoundingClientRect();
  if (event.clientY < bounds.top || event.clientY > bounds.bottom ||
      event.clientX < bounds.left || event.clientX > bounds.right) categoryDialog.close();
});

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
  const categoryInput = byId("new-category");
  const group = categoryInput ? categoryInput.value.trim() : "";
  form.dataset.busy = "1";
  try {
    const body = group ? {title, must_do: mustDo, list_group: group} : {title, must_do: mustDo};
    await request("/api/tasks", {method: "POST", body});
    input.value = "";
    byId("new-must").checked = false;
    if (categoryInput) categoryInput.value = "";
    newDialog.close();
    await loadToday();
    if (group) await loadCategories();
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

byId("sort-priority").setAttribute("aria-pressed", String(state.sortMode === "priority"));
byId("sort-category").setAttribute("aria-pressed", String(state.sortMode === "category"));
byId("sort-priority").addEventListener("click", () => setUpnextSortMode("priority"));
byId("sort-category").addEventListener("click", () => setUpnextSortMode("category"));

byId("category-filter").addEventListener("change", (event) => {
  state.categoryFilter = event.target.value;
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
  if (state.dragging || state.completing.size || state.renaming !== null || state.subtaskEditingTitle !== null || copyModalOpen() || liveNoteEditor()) return;
  loadToday({quiet: true});
});

// ---------- Search (beside Up next) ----------
//
// Searches every task, in every status, through /api/tasks/search. Debounced by 150ms.
// Selecting a result closes the dropdown and takes you to the task: it scrolls to and
// highlights the row where one exists on the Today page, opening a drawer first if that
// row lives in Later, or opens a detail dialog for a task not shown anywhere on Today.

let searchDebounceTimer = null;

function closeSearchDropdown() {
  state.search.open = false;
  state.search.activeIndex = -1;
  renderSearchResults();
}

function openSearchDropdown() {
  state.search.open = true;
  renderSearchResults();
}

function setSearchActive(index, scroll = true) {
  state.search.activeIndex = index;
  const panel = byId("task-search-results");
  const input = byId("task-search-input");
  Array.from(panel.children).forEach((child, position) => {
    if (child.getAttribute("role") === "option") child.setAttribute("aria-selected", String(position === index));
  });
  const active = state.search.results[index];
  if (active) {
    input.setAttribute("aria-activedescendant", `task-search-result-${active.id}`);
    if (scroll) {
      const node = panel.children[index];
      if (node) node.scrollIntoView({block: "nearest"});
    }
  } else {
    input.removeAttribute("aria-activedescendant");
  }
}

function searchResultTitle(item, words) {
  const node = makeElement("div", "task-search-result-title");
  const parts = titleParts(item.title);
  node.append(ownerTag(parts.tag));
  const text = parts.text;
  const lower = text.toLowerCase();
  const ranges = [];
  words.forEach((word) => {
    if (!word) return;
    let from = 0;
    while (from <= lower.length) {
      const index = lower.indexOf(word, from);
      if (index === -1) break;
      ranges.push([index, index + word.length]);
      from = index + word.length;
    }
  });
  ranges.sort((a, b) => a[0] - b[0]);
  const merged = [];
  ranges.forEach(([start, end]) => {
    const last = merged[merged.length - 1];
    if (last && start <= last[1]) last[1] = Math.max(last[1], end);
    else merged.push([start, end]);
  });
  const span = makeElement("span", "task-search-result-title-text");
  let cursor = 0;
  merged.forEach(([start, end]) => {
    if (start > cursor) span.append(document.createTextNode(text.slice(cursor, start)));
    span.append(makeElement("mark", null, text.slice(start, end)));
    cursor = end;
  });
  if (cursor < text.length) span.append(document.createTextNode(text.slice(cursor)));
  node.append(span);
  return node;
}

function searchResultMeta(item) {
  const meta = makeElement("div", "task-search-result-meta");
  meta.append(makeElement("span", "task-search-pill", item.section_label || item.status));
  if (item.list_group) meta.append(makeElement("span", "task-search-pill", item.list_group));
  if (item.due_date) meta.append(makeElement("span", "task-search-pill", `Due ${prettyDate(item.due_date)}`));
  if (item.notes_snippet) meta.append(makeElement("span", "task-search-result-notes", item.notes_snippet));
  return meta;
}

function searchResultRow(item, words, index) {
  const row = makeElement("div", "task-search-result");
  row.id = `task-search-result-${item.id}`;
  row.setAttribute("role", "option");
  row.setAttribute("aria-selected", String(index === state.search.activeIndex));
  row.append(searchResultTitle(item, words));
  row.append(searchResultMeta(item));
  row.addEventListener("mousedown", (event) => event.preventDefault());
  row.addEventListener("mouseenter", () => setSearchActive(index, false));
  row.addEventListener("click", () => chooseSearchResult(item));
  return row;
}

function renderSearchResults() {
  const panel = byId("task-search-results");
  const input = byId("task-search-input");
  const search = state.search;
  panel.replaceChildren();
  if (!search.open) {
    panel.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    return;
  }
  panel.hidden = false;
  input.setAttribute("aria-expanded", "true");
  if (search.error) {
    panel.append(makeElement("p", "task-search-error", search.error));
  } else if (!search.results.length) {
    panel.append(makeElement("p", "task-search-empty", search.loading ? "Searching..." : "No matching tasks."));
  } else {
    const words = search.query.toLowerCase().split(/\s+/).filter(Boolean);
    search.results.forEach((item, index) => panel.append(searchResultRow(item, words, index)));
  }
  if (search.activeIndex >= 0 && search.results[search.activeIndex]) {
    input.setAttribute("aria-activedescendant", `task-search-result-${search.results[search.activeIndex].id}`);
  } else {
    input.removeAttribute("aria-activedescendant");
  }
}

async function runSearch(text) {
  const requestId = ++state.search.requestId;
  state.search.loading = true;
  state.search.error = null;
  openSearchDropdown();
  try {
    const payload = await request(`/api/tasks/search?q=${encodeURIComponent(text)}&limit=20`);
    if (requestId !== state.search.requestId) return;
    state.search.results = payload.results || [];
    state.search.activeIndex = state.search.results.length ? 0 : -1;
  } catch (error) {
    if (requestId !== state.search.requestId) return;
    state.search.results = [];
    state.search.activeIndex = -1;
    state.search.error = error.message || "Could not search.";
  } finally {
    if (requestId === state.search.requestId) state.search.loading = false;
    renderSearchResults();
  }
}

function flashHighlight(node) {
  if (!node) return;
  node.classList.add("search-highlight");
  window.setTimeout(() => node.classList.remove("search-highlight"), 2600);
}

function scrollToRow(node) {
  if (!node) return false;
  node.scrollIntoView({behavior: prefersReducedMotion() ? "auto" : "smooth", block: "center"});
  flashHighlight(node);
  return true;
}

function findSearchRow(containerId, taskId) {
  const container = byId(containerId);
  if (!container) return null;
  return container.querySelector(`[data-task-id="${taskId}"]`);
}

async function showSearchDetail(item) {
  const dialog = byId("search-detail-dialog");
  const body = byId("search-detail-body");
  const actions = byId("search-detail-actions");
  body.replaceChildren();
  actions.replaceChildren();
  let task = null;
  try {
    const payload = await request(`/api/tasks/${item.id}`);
    task = payload.task;
  } catch (error) {
    task = null;
  }
  const title = (task && task.title) || item.title;
  byId("search-detail-heading").textContent = displayTitle(title);
  const list = makeElement("dl", "search-detail-list");
  const addField = (label, value) => {
    if (!value) return;
    list.append(makeElement("dt", null, label));
    list.append(makeElement("dd", null, value));
  };
  const parts = titleParts(title);
  addField("Owner", parts.tag || "");
  addField("Status", item.section_label || item.status);
  addField("Completed", task && task.closed_at ? easternFull(task.closed_at) : "");
  addField("Created", task && task.created_at ? easternFull(task.created_at) : (item.created_at ? easternFull(item.created_at) : ""));
  addField("Due", item.due_date ? prettyDate(item.due_date) : "");
  addField("List", item.list_group || "");
  addField("Notes", (task && task.notes) || item.notes_snippet || "");
  body.append(list);
  if (task && task.status === "done") {
    actions.append(actionButton("Reopen", async () => {
      dialog.close();
      await taskAction(task, "reopen");
    }));
  }
  actions.append(actionButton("Close", () => dialog.close()));
  if (typeof dialog.showModal === "function") dialog.showModal();
  else dialog.setAttribute("open", "");
}

async function chooseSearchResult(item) {
  closeSearchDropdown();
  byId("task-search-input").blur();
  if (item.section === "focus") {
    if (scrollToRow(findSearchRow("must-list", item.id) || findSearchRow("overflow-list", item.id))) return;
  } else if (item.section === "next") {
    if (!state.otherOpen) {
      state.otherOpen = true;
      if (state.today) renderOther(state.today.other_today);
    }
    if (scrollToRow(findSearchRow("other-list", item.id))) return;
  } else if (item.section === "later") {
    if (!state.laterOpen) {
      state.laterOpen = true;
      byId("later-panel").hidden = false;
      byId("later-toggle").setAttribute("aria-expanded", "true");
      await loadLater();
    }
    if (scrollToRow(findSearchRow("later-list", item.id))) return;
  } else if (item.section === "done_today") {
    if (scrollToRow(findSearchRow("focus-done", item.id) || findSearchRow("closed-list", item.id))) return;
  }
  await showSearchDetail(item);
}

const searchInput = byId("task-search-input");
const searchClear = byId("task-search-clear");

function updateSearchClearVisibility() {
  searchClear.hidden = !searchInput.value;
}

function clearSearch() {
  searchInput.value = "";
  state.search.query = "";
  state.search.results = [];
  state.search.activeIndex = -1;
  state.search.error = null;
  state.search.requestId += 1;
  state.search.loading = false;
  updateSearchClearVisibility();
  closeSearchDropdown();
}

searchInput.addEventListener("input", () => {
  const text = searchInput.value.trim();
  state.search.query = text;
  updateSearchClearVisibility();
  window.clearTimeout(searchDebounceTimer);
  if (!text) {
    clearSearch();
    return;
  }
  searchDebounceTimer = window.setTimeout(() => runSearch(text), 150);
});

searchInput.addEventListener("focus", () => {
  if (state.search.query && state.search.results.length) openSearchDropdown();
});

searchInput.addEventListener("keydown", (event) => {
  if (event.key === "ArrowDown") {
    event.preventDefault();
    if (!state.search.open) {
      openSearchDropdown();
      return;
    }
    setSearchActive(Math.min(state.search.activeIndex + 1, state.search.results.length - 1));
  } else if (event.key === "ArrowUp") {
    event.preventDefault();
    setSearchActive(Math.max(state.search.activeIndex - 1, 0));
  } else if (event.key === "Enter") {
    if (state.search.open && state.search.activeIndex >= 0) {
      event.preventDefault();
      const item = state.search.results[state.search.activeIndex];
      if (item) chooseSearchResult(item);
    }
  } else if (event.key === "Escape") {
    if (searchInput.value) {
      event.preventDefault();
      event.stopPropagation();
      clearSearch();
    } else if (state.search.open) {
      event.preventDefault();
      event.stopPropagation();
      closeSearchDropdown();
    } else {
      searchInput.blur();
    }
  }
});

searchClear.addEventListener("click", () => {
  clearSearch();
  searchInput.focus();
});

document.addEventListener("click", (event) => {
  const host = byId("task-search");
  if (host && !host.contains(event.target)) closeSearchDropdown();
});

byId("search-detail-close").addEventListener("click", () => byId("search-detail-dialog").close());

loadToday();
loadCategories();
window.setInterval(() => {
  if (document.hidden) return;
  if (state.dragging || state.completing.size || state.renaming !== null || state.subtaskEditingTitle !== null || copyModalOpen() || liveNoteEditor()) return;
  const active = document.activeElement;
  if (active && active.closest && active.closest("textarea, .copy-modal, .note-panel")) return;
  loadToday({quiet: true});
}, 60000);
