"use strict";
// 13-week planner UI. Vanilla JS, no dependencies. Every write goes through one queue.

const S = {
  data: null, view: "today", date: null, week: null,
  queue: Promise.resolve(), toastTimer: null, undoId: null,
  openTarget: null, editGoal: null, linkWt: null, confirmNew: false, lastGoal: "",
  morning: null, busy: false,
};
const DIRTY = new Map();
const $ = (id) => document.getElementById(id);
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const BLOCKS = [];
for (let hour = 5; hour <= 22; hour += 1) {
  for (const min of ["00", "30"]) BLOCKS.push(`${String(hour).padStart(2, "0")}:${min}`);
}

function h(tag, attrs = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "value") node.value = value;
    else node.setAttribute(key, value === true ? "" : String(value));
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return node;
}

function parseDay(text) { const [y, m, d] = text.split("-").map(Number); return new Date(y, m - 1, d); }
function isoDay(date) { return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`; }
function shiftDay(text, delta) { const d = parseDay(text); d.setDate(d.getDate() + delta); return isoDay(d); }
function shortDate(text) { const d = parseDay(text); return `${MONTHS[d.getMonth()]} ${d.getDate()}`; }
function longDate(text) { const d = parseDay(text); return `${DAYS[d.getDay()]}, ${MONTHS[d.getMonth()]} ${d.getDate()}`; }
function niceTime(block) { const [hh, mm] = block.split(":"); const n = Number(hh); const h12 = ((n + 11) % 12) + 1; return `${h12}:${mm}${n < 12 ? "a" : "p"}`; }
function thisMonday(text) { const d = parseDay(text); const shift = (d.getDay() + 6) % 7; d.setDate(d.getDate() - shift); return isoDay(d); }
function stripTag(title) { const m = /^\[[^\]]+\]\s*/i.exec(title || ""); return m ? title.slice(m[0].length) : (title || ""); }
function friendly(message) {
  const text = String(message || "Could not save.").trim();
  const capped = text.charAt(0).toUpperCase() + text.slice(1);
  return /[.!?]$/.test(capped) ? capped : `${capped}.`;
}

async function api(path, body) {
  const settings = {method: body === undefined ? "GET" : "POST", headers: {"X-Session": document.querySelector('meta[name="session"]').content}};
  if (body !== undefined) {
    settings.headers["Content-Type"] = "application/json";
    settings.headers["X-GAIL"] = "1";
    settings.body = JSON.stringify(body);
  }
  let response;
  try { response = await fetch(path, settings); } catch (error) { throw new Error("Can't reach the planner. Not saved."); }
  let payload;
  try { payload = await response.json(); } catch (error) { throw new Error("Can't reach the planner. Not saved."); }
  if (!response.ok) { const e = new Error(payload.message || "Request failed."); e.status = response.status; throw e; }
  return payload;
}

function viewQuery() {
  const q = new URLSearchParams();
  if (S.date) q.set("date", S.date);
  if (S.week) q.set("week", String(S.week));
  const text = q.toString();
  return text ? `?${text}` : "";
}

async function load() {
  try {
    if (S.data && S.date === S.data.today && isoDay(new Date()) !== S.data.today) S.date = null;
    const before = S.data ? S.data.today : null;
    S.data = await api(`/api/planner${viewQuery()}`);
    if (before && S.data.today !== before && S.date === before) {
      S.date = S.data.today;
      S.data = await api(`/api/planner${viewQuery()}`);
    }
    if (!S.date) S.date = S.data.date;
    render();
  } catch (error) {
    if (!S.data) $("view").replaceChildren(h("p", {class: "empty", text: friendly(error.message)}));
    else showToast(friendly(error.message), null, true);
  }
}

function withContext(path, body) {
  const payload = {...body};
  if (S.date && path.startsWith("/api/planner/day")) payload.date = payload.date || S.date;
  if (S.week && path.startsWith("/api/planner/week") && payload.week_number === undefined && !/\/\d+/.test(path)) payload.week_number = S.week;
  return payload;
}

// One queue for every write so the last response is always the newest state.
// silent: don't re-render (text fields keep focus). quiet: no toast. throwOnError: let the caller stop.
function write(path, body, options = {}) {
  const run = async () => {
    const result = await api(path + viewQuery(), withContext(path, body));
    S.data = result.state;
    const quiet = options.quiet || (!!S.morning && !options.loud);
    if (!quiet) {
      if (result.undo_id) showToast(result.label || "Saved", result.undo_id, false, options.short ? 6000 : 12000);
      else if (result.label) showToast(`Undone: ${result.label}`);
    }
    if (!options.silent) render();
    return result;
  };
  const job = S.queue.then(run);
  S.queue = job.catch(() => null);
  return job.catch((error) => {
    showToast(friendly(error.message), null, true);
    if (!options.silent) render();
    error.shown = true;
    if (options.throwOnError) throw error;
    return null;
  });
}

function flushDirty() {
  for (const get of DIRTY.values()) {
    const {path, body} = get();
    try {
      fetch(path + viewQuery(), {method: "POST", keepalive: true,
        headers: {"X-Session": document.querySelector('meta[name="session"]').content, "Content-Type": "application/json", "X-GAIL": "1"}, body: JSON.stringify(withContext(path, body))});
    } catch (error) { /* best effort on the way out */ }
  }
  DIRTY.clear();
}

function undo() {
  if (!S.undoId) return;
  const id = S.undoId;
  hideToast();
  write("/api/planner/undo", {undo_id: id});
}

function showToast(text, undoId = null, error = false, ms = null) {
  const toast = $("toast");
  $("toast-text").textContent = text;
  toast.classList.toggle("error", !!error);
  $("toast-undo").hidden = !undoId;
  S.undoId = undoId;
  toast.hidden = false;
  $("sr-live").textContent = text;
  clearTimeout(S.toastTimer);
  S.toastTimer = setTimeout(hideToast, ms || (undoId ? 12000 : error ? 6000 : 4000));
}
function hideToast() { $("toast").hidden = true; S.undoId = null; clearTimeout(S.toastTimer); }

// ---------- shared pieces ----------

// Text field that autosaves quietly while typing and confirms on blur. Text is never wiped on a failed save.
function field(kind, value, placeholder, path, makeBody, attrs = {}) {
  const node = kind === "area"
    ? h("textarea", {class: "plan-field", placeholder, rows: 3, ...attrs})
    : h("input", {class: "plan-field", type: "text", placeholder, autocomplete: "off", ...attrs});
  node.value = value || "";
  let saved = (value || "").trim();
  let timer = null;
  let sessionUndo = null;
  let inflight = null;
  const commit = (fromBlur) => {
    clearTimeout(timer);
    timer = null;
    const next = node.value.trim();
    if (next === inflight) return;
    if (next === saved) {
      DIRTY.delete(node);
      if (fromBlur && sessionUndo) { showToast(sessionUndo.label, sessionUndo.id, false, 6000); sessionUndo = null; }
      return;
    }
    inflight = next;
    write(path, makeBody(next || null), {silent: true, quiet: !fromBlur, short: true}).then((result) => {
      inflight = null;
      if (!result) return;
      saved = next;
      if (node.value.trim() === next) DIRTY.delete(node);
      if (fromBlur) sessionUndo = null;
      else if (result.undo_id) sessionUndo = {id: result.undo_id, label: result.label || "Saved"};
    });
  };
  node.addEventListener("input", () => {
    DIRTY.set(node, () => ({path, body: makeBody(node.value.trim() || null)}));
    clearTimeout(timer);
    timer = setTimeout(() => commit(false), 1500);
  });
  node.addEventListener("change", () => commit(true));
  node.addEventListener("blur", () => { if (timer) commit(true); });
  if (kind !== "area") node.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); node.blur(); } });
  return node;
}

function labeled(text, hint, control, id) {
  control.id = id;
  return h("div", {class: "plan-section"},
    h("label", {class: "plan-h2", for: id, text}),
    hint ? h("p", {class: "plan-hint", text: hint}) : null,
    control);
}

function goalSelect(goals, value, label = "No goal") {
  const select = h("select", {class: "plan-select", "aria-label": "Goal"});
  select.append(h("option", {value: "", text: label}));
  goals.forEach((g) => select.append(h("option", {value: String(g.id), text: `${g.position}. ${g.title}`})));
  select.value = value ? String(value) : "";
  return select;
}

function goalNumber(d, goalId) { const g = d.goals.find((x) => x.id === goalId); return g ? g.position : null; }

function taskSelect(tasks, placeholder, d, forGoal = null) {
  const select = h("select", {class: "plan-select", "aria-label": placeholder});
  select.append(h("option", {value: "", text: placeholder}));
  tasks.forEach((t) => {
    const n = t.goal_id && t.goal_id !== forGoal ? goalNumber(d, t.goal_id) : null;
    select.append(h("option", {value: String(t.id), text: `${stripTag(t.title)}${n ? ` (goal ${n})` : ""}`}));
  });
  return select;
}

// Picker for a daily Target: this week's targets first, then open list items.
function targetPicker(d, current, label) {
  const select = h("select", {class: "plan-select", "aria-label": label});
  select.append(h("option", {value: "", text: label}));
  const weekly = d.week ? d.week.targets.filter((t) => !t.done) : [];
  if (weekly.length) {
    const group = h("optgroup", {label: "This week's targets"});
    weekly.forEach((t) => group.append(h("option", {value: `w:${t.id}`, text: t.text})));
    select.append(group);
  }
  if (d.open_tasks.length) {
    const group = h("optgroup", {label: "From your list"});
    d.open_tasks.forEach((t) => group.append(h("option", {value: `t:${t.id}`, text: stripTag(t.title)})));
    select.append(group);
  }
  const has = (v) => [...select.options].some((o) => o.value === v);
  if (current && current.task && !has(`t:${current.task.id}`)) {
    const tag = {done: " (done)", later: " (Later)", dropped: " (dropped)"}[current.task.status] || "";
    select.append(h("option", {value: `t:${current.task.id}`, text: `${stripTag(current.task.title)}${tag}`}));
  } else if (current && !current.task && current.week_target_id && !has(`w:${current.week_target_id}`)) {
    select.append(h("option", {value: `w:${current.week_target_id}`, text: `${current.text || "Weekly target"} (done)`}));
  }
  if (current && current.task) select.value = `t:${current.task.id}`;
  else if (current && current.week_target_id && !current.task) select.value = `w:${current.week_target_id}`;
  if (select.selectedIndex < 0) select.value = "";
  return select;
}

function pickerBody(d, value) {
  if (!value) return null;
  const [kind, raw] = value.split(":");
  const id = Number(raw);
  if (kind === "t") return {task_id: id};
  const wt = d.week ? d.week.targets.find((t) => t.id === id) : null;
  return wt ? {text: wt.text, task_id: null, week_target_id: id} : null;
}

// Keep one list item or weekly target in one slot: disable it in the other pickers.
function syncPickers(pickers) {
  const taken = pickers.map((p) => p.value).filter(Boolean);
  pickers.forEach((p) => {
    [...p.options].forEach((o) => { o.disabled = !!o.value && o.value !== p.value && taken.includes(o.value); });
  });
}

function blockEditor(initial) {
  const chosen = new Set(initial);
  const chips = h("div", {class: "chips", role: "group", "aria-label": "Time blocks"});
  const draw = () => {
    chips.replaceChildren();
    [...chosen].sort().forEach((b) => chips.append(h("button", {type: "button", class: "chip", "aria-pressed": "true",
      "aria-label": `Remove ${niceTime(b)} block`, onclick: () => { chosen.delete(b); draw(); }}, niceTime(b), " ×")));
  };
  draw();
  const add = h("select", {class: "plan-select", "aria-label": "Add a 30 minute block"});
  add.append(h("option", {value: "", text: "Add a 30 min block"}));
  BLOCKS.forEach((b) => add.append(h("option", {value: b, text: niceTime(b)})));
  add.addEventListener("change", () => { if (add.value) chosen.add(add.value); add.value = ""; draw(); });
  return {node: h("div", {class: "plan-stack"}, add, chips), value: () => [...chosen].sort(), changed: () => [...chosen].sort().join() !== [...initial].sort().join()};
}

function progressBar(percent, label) {
  const bar = h("span");
  bar.style.setProperty("--p", `${Math.max(0, Math.min(100, percent))}%`);
  return h("div", {class: "progress", role: "img", "aria-label": `${label} ${percent} percent`},
    h("div", {class: "bar"}, bar), h("span", {text: `${percent}%`}));
}

function weeksStrip(current) {
  const strip = h("div", {class: "weeks-strip", "aria-hidden": "true"});
  for (let n = 1; n <= 13; n += 1) strip.append(h("span", {class: n < current ? "past" : (n === current ? "now" : "")}));
  return strip;
}

function quarterLine(q) {
  if (!q) return "No quarter yet";
  if (q.status === "upcoming") return `Quarter starts ${shortDate(q.start_date)}`;
  if (q.status === "finished") return `Quarter ended ${shortDate(q.end_date)}`;
  return `Week ${q.week_number} of 13`;
}

function checkRow(id, checked, text, onToggle, extra = []) {
  const box = h("input", {type: "checkbox", class: "milestone-check", id});
  box.checked = checked;
  box.addEventListener("change", () => onToggle(box.checked));
  return h("li", {}, h("label", {class: "check-label", for: id}, box,
    h("span", {class: checked ? "done-text item-title" : "item-title", text})), ...extra);
}

// ---------- Today ----------

function targetMeta(t) {
  const bits = [];
  if (t.goal_title) bits.push(t.goal_title);
  if (t.task && t.task.status === "dropped") bits.push("Dropped from list");
  else if (t.task && t.task.status === "later") bits.push("Moved to Later");
  else if (t.task && !t.goal_title) bits.push("On your list");
  else if (t.week_target_id) bits.push("Weekly target");
  if (t.time_blocks.length) bits.unshift(t.time_blocks.map(niceTime).join(", "));
  return bits;
}

function targetEditor(t, d) {
  const text = h("input", {class: "plan-field", type: "text", id: `t-text-${t.slot}`, placeholder: `Target ${t.slot}`, "aria-label": `Target ${t.slot} text`, maxlength: 500});
  text.value = t.task || t.week_target_id ? "" : (t.text || "");
  const pick = targetPicker(d, t, "Or pick a weekly target or list item");
  pick.id = `t-pick-${t.slot}`;
  const others = d.day.targets.filter((x) => x.slot !== t.slot);
  [...pick.options].forEach((o) => {
    if (others.some((x) => (x.task && o.value === `t:${x.task.id}`) || (!x.task && x.week_target_id && o.value === `w:${x.week_target_id}`))) o.disabled = true;
  });
  pick.addEventListener("change", () => { if (pick.value) text.value = ""; });
  text.addEventListener("input", () => { if (text.value.trim()) pick.value = ""; });
  const goal = goalSelect(d.goals, t.goal_id);
  const blocks = blockEditor(t.time_blocks);
  const save = () => {
    const body = {};
    const picked = !text.value.trim() ? pickerBody(d, pick.value) : null;
    if (picked) Object.assign(body, picked);
    else if (text.value.trim()) Object.assign(body, {text: text.value.trim(), task_id: null, week_target_id: null});
    else if (t.empty) { S.openTarget = null; render(); return; }
    if (d.goals.length && String(t.goal_id || "") !== goal.value) body.goal_id = goal.value ? Number(goal.value) : null;
    if (blocks.changed()) body.time_blocks = blocks.value();
    S.openTarget = null;
    if (!Object.keys(body).length) { render(); return; }
    write(`/api/planner/day/targets/${t.slot}`, body);
  };
  return h("div", {class: "plan-stack target-editor"}, text, pick, d.goals.length ? goal : null, blocks.node,
    h("div", {class: "plan-row"},
      h("button", {type: "button", class: "plan-btn primary small", onclick: save}, "Save"),
      h("button", {type: "button", class: "plan-btn ghost small", onclick: () => { S.openTarget = null; render(); }}, "Cancel"),
      t.empty ? null : h("button", {type: "button", class: "plan-btn ghost small", onclick: () => { S.openTarget = null; write(`/api/planner/day/targets/${t.slot}/clear`, {}); }}, "Clear")));
}

function targetsList(d) {
  const list = h("ol", {class: "target-list"});
  d.day.targets.forEach((t) => {
    const gone = t.task && !["open", "done"].includes(t.task.status);
    const ring = h("button", {type: "button", class: "target-ring", id: "target-ring-" + t.slot, disabled: t.empty || gone,
      "aria-label": t.empty ? `Target ${t.slot} is empty` : `${t.done ? "Reopen" : "Complete"} target ${t.slot}: ${stripTag(t.text)}`,
      onclick: () => write(`/api/planner/day/targets/${t.slot}`, {done: !t.done})}, h("span", {class: "ring", text: t.done ? "✓" : String(t.slot)}));
    const body = h("div", {class: "target-body"},
      t.empty ? h("p", {class: "target-text target-empty", text: "Open slot"}) : h("p", {class: "target-text", text: stripTag(t.text)}));
    const meta = targetMeta(t);
    if (meta.length) body.append(h("div", {class: "target-meta"}, meta.map((m) => h("span", {text: m}))));
    if (S.openTarget === t.slot) body.append(targetEditor(t, d));
    const item = h("li", {class: `target${t.done ? " done" : ""}${gone ? " gone" : ""}`}, ring, body);
    if (S.openTarget !== t.slot) {
      item.append(h("button", {type: "button", class: "plan-btn ghost small target-edit", "aria-label": `Edit target ${t.slot}`,
        onclick: () => { S.openTarget = t.slot; render(); }}, t.empty ? "Set" : "Edit"));
    }
    list.append(item);
  });
  return list;
}

function dayField(key, label, hint, kind, value, id) {
  return labeled(label, hint, field(kind, value, label, "/api/planner/day", (v) => ({[key]: v}), {maxlength: 500}), id);
}

function renderToday(d) {
  const view = [];
  const isToday = d.date === d.today;
  if (isToday && !d.day.morning_done_at) {
    view.push(h("div", {class: "morning-cta"},
      h("p", {}, h("strong", {text: d.quarter ? "Morning plan" : "Set up your 13 weeks"}),
        d.quarter ? "Quarter, week, then today. A few minutes." : "Up to three goals, then today. Every step can be skipped."),
      h("button", {type: "button", class: "plan-btn primary", onclick: () => startMorning()}, "Start")));
  }
  const nav = [h("button", {type: "button", class: "plan-btn ghost small", "aria-label": "Previous day", onclick: () => { S.date = shiftDay(d.date, -1); load(); }}, "‹"),
    h("div", {class: "plan-period"}, h("strong", {text: longDate(d.date)}),
      d.quarter ? h("p", {class: "plan-kicker", text: quarterLine(d.quarter)}) : null)];

  nav.push(h("button", {type: "button", class: "plan-btn ghost small", "aria-label": "Next day", onclick: () => { S.date = shiftDay(d.date, 1); load(); }}, "›"));
  const day = d.day;
  view.push(h("div", {class: "plan-overview"}, h("div", {class: "week-nav"}, nav),
    d.quarter ? weeksStrip(d.quarter.week_number) : null));
  if (!isToday) view.push(h("button", {type: "button", class: "plan-btn soft small return-today",
    onclick: () => { S.date = d.today; load(); }}, "Back to today"));
  const chosen = day.targets.filter(t => !t.empty);
  const done = chosen.filter(t => t.done).length;
  const heading = h("h2", {text: "Targets"});
  if (chosen.length) heading.append(h("span", {class: "target-count", text: `${done} of ${chosen.length} done`}));
  view.push(h("div", {class: "plan-section daily-targets"}, heading, targetsList(d)));
  view.push(dayField("goal", "Today’s goal", null, "area", day.goal, "f-goal"));
  view.push(dayField("grateful", "I’m grateful for", null, "area", day.grateful, "f-grateful"));
  view.push(dayField("great", "What will make today great", null, "input", day.great, "f-great"));
  const refl = h("div", {class: "plan-section", id: "reflection"}, h("h2", {text: "Evening reflection"}));
  refl.append(h("div", {class: "plan-stack"},
    field("area", day.reflection.wins, "Wins", "/api/planner/day", (v) => ({ref_wins: v}), {maxlength: 4000, "aria-label": "Wins", id: "f-ref-wins"}),
    field("area", day.reflection.lessons, "Lessons", "/api/planner/day", (v) => ({ref_lessons: v}), {maxlength: 4000, "aria-label": "Lessons", id: "f-ref-lessons"}),
    field("area", day.reflection.improve, "What to improve", "/api/planner/day", (v) => ({ref_improve: v}), {maxlength: 4000, "aria-label": "What to improve", id: "f-ref-improve"})));
  view.push(refl);
  if (isToday && day.morning_done_at) {
    view.push(h("button", {type: "button", class: "plan-btn ghost small", onclick: () => startMorning()}, "Walk through the morning plan again"));
  }
  return view;
}

// ---------- Week ----------

function weekTargetRow(t, d) {
  const extra = [];
  if (t.items.length) extra.push(h("span", {class: "item-state", text: `${t.items.filter((i) => i.status === "done").length}/${t.items.length} items`}));
  extra.push(h("button", {type: "button", class: "plan-btn ghost small", "aria-label": `Link a list item to ${t.text}`, "aria-expanded": String(S.linkWt === t.id),
    onclick: () => { S.linkWt = S.linkWt === t.id ? null : t.id; render(); }}, "Link"));
  extra.push(h("button", {type: "button", class: "plan-btn ghost small", "aria-label": `Remove ${t.text}`,
    onclick: () => write(`/api/planner/week/targets/${t.id}/delete`, {}, {loud: true})}, "×"));
  const row = checkRow(`wt-${t.id}`, t.done, t.text, (done) => write(`/api/planner/week/targets/${t.id}`, {done}), extra);
  if (S.linkWt !== t.id) return row;
  const pick = taskSelect(d.open_tasks.filter((x) => x.week_target_id !== t.id), "Link an item from your list", d, t.goal_id);
  pick.addEventListener("change", () => { if (pick.value) { S.linkWt = null; write("/api/planner/links", {task_id: Number(pick.value), week_target_id: t.id}); } });
  const items = t.items.map((i) => h("li", {}, h("span", {class: i.status === "done" ? "done-text item-title" : "item-title", text: stripTag(i.title)}),
    h("button", {type: "button", class: "plan-btn ghost small", "aria-label": `Unlink ${stripTag(i.title)}`, onclick: () => write(`/api/planner/links/${i.id}/delete`, {})}, "×")));
  return [row, h("li", {class: "link-panel"}, h("div", {class: "plan-stack"}, items.length ? h("ul", {class: "linked"}, items) : null, pick))];
}

function weekTargetsBlock(d, compact = false) {
  const w = d.week;
  const wrap = h("div", {class: "plan-section"}, h("h2", {text: "Weekly targets"}));
  if (!compact) wrap.append(h("p", {class: "plan-hint", text: "What has to happen this week to move each goal."}));
  const groups = [...d.goals.map((g) => ({id: g.id, title: `${g.position}. ${g.title}`})), {id: null, title: "Other"}];
  groups.forEach((g) => {
    const rows = w.targets.filter((t) => (t.goal_id || null) === g.id);
    if (!rows.length) return;
    if (d.goals.length) wrap.append(h("p", {class: "goal-sub", text: g.title}));
    wrap.append(h("ul", {class: "milestones"}, rows.map((t) => weekTargetRow(t, d))));
  });
  if (!w.targets.length) wrap.append(h("p", {class: "empty", text: "No weekly targets yet."}));
  const input = h("input", {class: "plan-field", type: "text", id: compact ? "m-wt-new" : "wt-new", placeholder: "Add a weekly target", "aria-label": "New weekly target", maxlength: 500});
  const goal = goalSelect(d.goals, S.lastGoal);
  goal.id = compact ? "m-wt-goal" : "wt-goal";
  goal.addEventListener("change", () => { S.lastGoal = goal.value; });
  const add = () => {
    const text = input.value.trim();
    if (!text) { input.focus(); return; }
    S.lastGoal = goal.value;
    write("/api/planner/week/targets", {text, week_number: w.week_number, goal_id: goal.value ? Number(goal.value) : null})
      .then((r) => { if (r && compact) drawMorning(false); const n = $(input.id); if (n) n.focus({preventScroll: true}); });
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } });
  wrap.append(h("div", {class: "plan-stack"}, input, d.goals.length ? goal : null,
    h("button", {type: "button", class: "plan-btn soft small", onclick: add}, "Add target")));
  return wrap;
}

function weekField(w, key, label, id, aria) {
  return field("area", w.review[key.replace("review_", "")], label, "/api/planner/week", (v) => ({[key]: v, week_number: w.week_number}), {"aria-label": aria, id, maxlength: 4000});
}

function renderWeek(d) {
  if (!d.quarter) return [setupCard(d)];
  if (!d.week) {
    return [h("p", {class: "plan-kicker", text: quarterLine(d.quarter)}),
      h("p", {class: "empty", text: d.quarter.status === "finished" ? "This quarter is done. Start a new one on the Quarter tab." : "The quarter has not started yet."})];
  }
  const w = d.week;
  const view = [];
  view.push(h("div", {class: "plan-overview"}, h("div", {class: "week-nav"},
    h("button", {type: "button", class: "plan-btn ghost small", disabled: w.week_number <= 1, "aria-label": "Previous week",
      onclick: () => { S.week = w.week_number - 1; S.linkWt = null; load(); }}, "‹"),
    h("div", {class: "plan-period"}, h("strong", {text: `Week ${w.week_number} of 13`}),
      h("p", {class: "plan-kicker", text: `${shortDate(w.start)} to ${shortDate(w.end)}`})) ,
    h("button", {type: "button", class: "plan-btn ghost small", disabled: w.week_number >= 13, "aria-label": "Next week",
      onclick: () => { S.week = w.week_number + 1; S.linkWt = null; load(); }}, "›")), weeksStrip(w.week_number)));
  if (!w.is_current) view.push(h("button", {type: "button", class: "plan-btn soft small", onclick: () => { S.week = null; load(); }}, "This week"));
  view.push(labeled("Weekly preview", "Look ahead. What matters most this week?",
    field("area", w.preview, "Weekly preview", "/api/planner/week", (v) => ({preview: v, week_number: w.week_number}), {maxlength: 4000}), "f-preview"));
  view.push(weekTargetsBlock(d));
  const review = h("div", {class: "plan-section"}, h("h2", {text: "Weekly review"}),
    h("p", {class: "plan-hint", text: "End of week. Be honest, be brief."}));
  review.append(h("div", {class: "plan-stack"},
    weekField(w, "review_wins", "Wins", "f-wk-wins", "Weekly wins"),
    weekField(w, "review_lessons", "Lessons", "f-wk-lessons", "Weekly lessons"),
    weekField(w, "review_improve", "What to improve", "f-wk-improve", "Weekly improvements")));
  view.push(review);
  return view;
}

// ---------- Quarter / goals ----------

function setupCard(d) {
  const start = h("input", {class: "plan-field", type: "date", id: "q-start-new", "aria-label": "Quarter start date"});
  start.value = thisMonday(d.today);
  return h("div", {class: "goal-card"},
    h("p", {class: "plan-kicker", text: "13 weeks"}),
    h("h2", {class: "plan-title", text: "Set up your quarter"}),
    h("p", {class: "plan-hint", text: "Pick up to three goals for the next 13 weeks. You can change them any time."}),
    h("div", {class: "plan-stack"},
      h("button", {type: "button", class: "plan-btn primary wide", onclick: () => startMorning()}, "Guided setup"),
      h("p", {class: "plan-hint", text: "Or just set the start date:"}),
      start,
      h("button", {type: "button", class: "plan-btn soft", onclick: () => write("/api/planner/quarter", {start_date: start.value})}, "Start quarter")));
}

function goalEditor(g) {
  const title = h("input", {class: "plan-field", type: "text", id: "g-title", placeholder: "Goal", "aria-label": "Goal title", maxlength: 200});
  title.value = g ? g.title : "";
  const why = h("textarea", {class: "plan-field", id: "g-why", placeholder: "Why it matters", rows: 2, "aria-label": "Why it matters"});
  why.value = g && g.why ? g.why : "";
  const miles = h("textarea", {class: "plan-field", id: "g-miles", placeholder: "Milestones, one per line", rows: 3, "aria-label": "Milestones, one per line"});
  miles.value = g ? g.milestones.map((m) => m.text).join("\n") : "";
  const road = h("textarea", {class: "plan-field", id: "g-road", placeholder: "Roadmap: how you get there", rows: 3, "aria-label": "Roadmap"});
  road.value = g && g.roadmap ? g.roadmap : "";
  const save = () => {
    if (!title.value.trim()) { title.focus(); return; }
    const old = g ? g.milestones : [];
    const milestones = miles.value.split("\n").map((s) => s.trim()).filter(Boolean)
      .map((text) => ({text, done: !!(old.find((m) => m.text === text) || {}).done}));
    const body = {title: title.value.trim(), why: why.value.trim() || null, roadmap: road.value.trim() || null, milestones};
    write(g ? `/api/planner/goals/${g.id}` : "/api/planner/goals", body, {silent: true}).then((r) => {
      if (r) { S.editGoal = null; render(); }
    });
  };
  setTimeout(() => { if (!g) title.focus({preventScroll: true}); }, 0);
  return h("div", {class: "goal-card plan-stack"}, title, why, miles, road,
    h("div", {class: "plan-row"},
      h("button", {type: "button", class: "plan-btn primary small", onclick: save}, g ? "Save goal" : "Add goal"),
      h("button", {type: "button", class: "plan-btn ghost small", onclick: () => { S.editGoal = null; render(); }}, "Cancel")));
}

function goalCard(g, d) {
  if (S.editGoal === g.id) return goalEditor(g);
  const card = h("article", {class: "goal-card"},
    h("div", {class: "goal-head"}, h("h3", {class: "goal-title"}, h("span", {class: "goal-num", text: `${g.position}.`}), g.title)),
    g.why ? h("p", {class: "goal-why", text: g.why}) : null,
    progressBar(g.progress.percent, g.title));
  if (g.milestones.length) {
    card.append(h("p", {class: "goal-sub", text: `Milestones ${g.progress.milestones_done}/${g.progress.milestones_total}`}));
    card.append(h("ul", {class: "milestones"}, g.milestones.map((m, index) =>
      checkRow(`ms-${g.id}-${index}`, m.done, m.text, (done) => write(`/api/planner/goals/${g.id}`, {milestone_done: {index, done}})))));
  }
  if (g.roadmap) card.append(h("p", {class: "goal-sub", text: "Roadmap"}), h("p", {class: "goal-roadmap", text: g.roadmap}));
  card.append(h("p", {class: "goal-sub", text: `List items ${g.progress.items_done}/${g.progress.items_total}`}));
  if (g.items.length) {
    card.append(h("ul", {class: "linked"}, g.items.map((i) => h("li", {},
      h("span", {class: i.status === "done" ? "done-text item-title" : "item-title", text: stripTag(i.title)}),
      h("span", {class: "item-state", text: i.status === "done" ? "Done" : "Open"}),
      h("button", {type: "button", class: "plan-btn ghost small", "aria-label": `Unlink ${stripTag(i.title)}`,
        onclick: () => write(`/api/planner/links/${i.id}/delete`, {})}, "×")))));
  }
  const linkable = d.open_tasks.filter((t) => t.goal_id !== g.id);
  if (linkable.length) {
    const pick = taskSelect(linkable, "Link an item from your list", d, g.id);
    pick.id = `g-link-${g.id}`;
    pick.addEventListener("change", () => { if (pick.value) write("/api/planner/links", {task_id: Number(pick.value), goal_id: g.id}); });
    card.append(pick);
  }
  card.append(h("div", {class: "goal-actions"},
    h("button", {type: "button", class: "plan-btn ghost small", onclick: () => { S.editGoal = g.id; render(); }}, "Edit"),
    h("button", {type: "button", class: "plan-btn ghost small", onclick: () => write(`/api/planner/goals/${g.id}/delete`, {})}, "Remove")));
  return card;
}

function newQuarterControl(d) {
  const q = d.quarter;
  const start = () => { S.confirmNew = false; write("/api/planner/quarter", {new: true, start_date: thisMonday(d.today)}); };
  if (q.status === "finished") return h("button", {type: "button", class: "plan-btn primary wide", onclick: start}, "Start a new quarter");
  if (!S.confirmNew) return h("button", {type: "button", class: "plan-btn ghost small", onclick: () => { S.confirmNew = true; render(); }}, "Start a new quarter");
  return h("div", {class: "confirm-box", role: "group", "aria-label": "Confirm new quarter"},
    h("p", {text: `Archive ${d.goals.length ? "these goals" : "this quarter"} and start fresh from ${shortDate(thisMonday(d.today))}?`}),
    h("div", {class: "plan-row"},
      h("button", {type: "button", class: "plan-btn primary small", onclick: start}, "Archive and start"),
      h("button", {type: "button", class: "plan-btn ghost small", onclick: () => { S.confirmNew = false; render(); }}, "Cancel")));
}

function renderQuarter(d) {
  if (!d.quarter) return [setupCard(d)];
  const q = d.quarter;
  const view = [h("div", {class: "plan-overview"},
    h("p", {class: "plan-kicker", text: `${quarterLine(q)} · ${shortDate(q.start_date)} to ${shortDate(q.end_date)}`}),
    h("h2", {class: "plan-title", text: q.title || "This quarter"}), weeksStrip(q.week_number))];
  d.goals.forEach((g) => view.push(goalCard(g, d)));
  if (S.editGoal === "new") view.push(goalEditor(null));
  else if (d.goals.length < 3) view.push(h("button", {type: "button", class: "plan-btn soft wide", onclick: () => { S.editGoal = "new"; render(); }}, d.goals.length ? "Add a goal" : "Add your first goal"));
  const start = h("input", {class: "plan-field", type: "date", id: "q-start", "aria-label": "Quarter start date"});
  start.value = q.start_date;
  view.push(h("details", {class: "plan-section quarter-settings", open: q.status === "finished" || S.confirmNew},
    h("summary", {class: "goal-sub", text: "Quarter settings"}),
    h("div", {class: "plan-stack"},
      field("input", q.title, "Quarter name (optional)", "/api/planner/quarter", (v) => ({title: v}), {"aria-label": "Quarter name", id: "q-title", maxlength: 120}),
      h("div", {class: "plan-row"}, start, h("button", {type: "button", class: "plan-btn ghost small", onclick: () => write("/api/planner/quarter", {start_date: start.value})}, "Change start")),
      newQuarterControl(d))));
  return view;
}

// ---------- render + tabs ----------

function render() {
  const d = S.data;
  if (!d) return;
  document.querySelectorAll(".plan-tab").forEach((tab) => {
    const on = tab.dataset.view === S.view;
    tab.setAttribute("aria-selected", String(on));
    tab.tabIndex = on ? 0 : -1;
  });
  const active = document.activeElement;
  const keep = active && active.id && $("view").contains(active) ? active.id : null;
  const caret = keep && typeof active.selectionStart === "number" ? [active.selectionStart, active.selectionEnd] : null;
  const carry = {};
  for (const node of DIRTY.keys()) if (node.id && $("view").contains(node)) carry[node.id] = node.value;
  if (keep && ["INPUT", "TEXTAREA"].includes(active.tagName) && !["checkbox", "date"].includes(active.type)) carry[keep] = active.value;
  const parts = S.view === "week" ? renderWeek(d) : S.view === "quarter" ? renderQuarter(d) : renderToday(d);
  $("view").setAttribute("aria-labelledby", "tab-" + S.view);
  $("view").replaceChildren(...parts.flat());
  for (const node of [...DIRTY.keys()]) if (!node.isConnected) DIRTY.delete(node);
  for (const [id, value] of Object.entries(carry)) {
    const n = $(id);
    if (n && n.value !== value) { n.value = value; n.dispatchEvent(new Event("input")); }
  }
  if (keep && $(keep)) {
    $(keep).focus({preventScroll: true});
    if (caret && typeof $(keep).setSelectionRange === "function") { try { $(keep).setSelectionRange(caret[0], caret[1]); } catch (e) { /* ignore */ } }
  }
  if (S.morning) drawMorning(false);
}

function setView(view, push = true) {
  S.view = ["today", "week", "quarter"].includes(view) ? view : "today";
  S.openTarget = null; S.editGoal = null; S.linkWt = null; S.confirmNew = false;
  if (S.view !== "week") S.week = null;
  if (push) history.replaceState(null, "", `#${S.view}`);
  load();
}

// ---------- morning flow ----------

function morningSteps(d) {
  const steps = [];
  if (!d.quarter || d.quarter.status === "finished") steps.push("setup");
  else steps.push("quarter");
  const prev = d.prev_week;
  if (d.quarter && d.quarter.status === "active" && prev && !(prev.review.wins || prev.review.lessons || prev.review.improve)) steps.push("review");
  steps.push("week", "grateful", "goal", "targets", "great", "done");
  return steps;
}

function setMorningOpen(open) {
  $("morning").hidden = !open;
  document.body.classList.toggle("morning-open", open);
  // Phones: the bottom tab bar hides while the morning flow is open (nav.css, body.sheet-open).
  document.body.classList.toggle("sheet-open", open);
  const root = $("plan-root");
  if (open) root.setAttribute("inert", ""); else root.removeAttribute("inert");
}

function startMorning() {
  S.week = null;
  api("/api/planner").then((data) => {
    S.data = data;
    S.date = data.today;
    S.morning = {steps: morningSteps(data), i: 0, collect: null, lastStep: null};
    hideToast();
    setMorningOpen(true);
    history.replaceState(null, "", "#morning");
    drawMorning(true);
  }).catch((e) => showToast(friendly(e.message), null, true));
}

async function closeMorning() {
  const m = S.morning;
  if (!m || S.busy) return;
  S.busy = true;
  try {
    if (m.collect) await m.collect();
    await S.queue;
  } catch (error) {
    S.busy = false;
    return; // keep the flow open so nothing typed is lost; the error toast explains
  }
  S.busy = false;
  try { localStorage.setItem("gail-morning-closed", S.data ? S.data.today : ""); } catch (e) { /* private mode */ }
  S.morning = null;
  setMorningOpen(false);
  history.replaceState(null, "", `#${S.view}`);
  load();
}

function stepIntro(kicker, title, hint) {
  return [h("p", {class: "plan-kicker", text: kicker}), h("h2", {class: "plan-title", id: "morning-title", tabindex: "-1", text: title}),
    hint ? h("p", {class: "plan-hint", text: hint}) : null];
}

const strict = {silent: true, quiet: true, throwOnError: true};

function drawMorning(focusTitle = true) {
  const m = S.morning;
  if (!m) return;
  const d = S.data;
  let step = m.steps[m.i];
  if (step === "quarter" && !d.quarter) step = m.steps[m.i] = "setup";
  const box = $("morning-step");
  const active = document.activeElement;
  const keepId = active && box.contains(active) && active.id && !focusTitle ? active.id : null;
  const carry = {};
  if (m.lastStep === step) {
    box.querySelectorAll("input[id], textarea[id], select[id]").forEach((n) => { if (n.type !== "checkbox") carry[n.id] = n.value; });
    box.querySelectorAll("details[id]").forEach((n) => { carry[n.id] = n.open ? "open" : ""; });
  }
  m.lastStep = step;
  box.replaceChildren();
  m.collect = null;
  const dots = h("div", {class: "dots", "aria-hidden": "true"}, m.steps.map((_, k) => h("span", {class: k <= m.i ? "on" : ""})));
  $("morning-progress").replaceChildren(h("span", {class: "sr-only", text: `Step ${m.i + 1} of ${m.steps.length}`}), dots);
  $("morning-back").disabled = m.i === 0;
  $("morning-skip").hidden = step === "done";
  $("morning-next").textContent = step === "done" ? "Finish" : "Next";
  const q = d.quarter;
  if (step === "setup") {
    const start = h("input", {class: "plan-field", type: "date", id: "m-start", "aria-label": "Quarter start date"});
    start.value = thisMonday(d.today);
    const goals = [1, 2, 3].map((n) => h("input", {class: "plan-field", type: "text", id: `m-goal-${n}`, placeholder: `Goal ${n}${n > 1 ? " (optional)" : ""}`, "aria-label": `Goal ${n}`, maxlength: 200}));
    box.append(...stepIntro("Your 13 weeks", q ? "Start a new quarter" : "Let's set up your quarter",
      "Up to three goals for the next 13 weeks. Keep each one short. Milestones and a roadmap can wait."),
      h("div", {class: "plan-stack"}, h("label", {class: "plan-h2", for: "m-start", text: "Week 1 starts"}), start, ...goals));
    m.collect = async () => {
      if (!m.quarterMade) {
        await write("/api/planner/quarter", q ? {new: true, start_date: start.value} : {start_date: start.value}, strict);
        m.quarterMade = true;
      }
      for (const g of goals) {
        if (g.value.trim()) { await write("/api/planner/goals", {title: g.value.trim()}, strict); g.value = ""; }
      }
      if (S.data.quarter) {
        m.steps[m.i] = "quarter";
        const rebuilt = morningSteps(S.data);
        m.steps = [...m.steps.slice(0, m.i + 1), ...rebuilt.slice(1)];
      }
    };
  } else if (step === "quarter") {
    box.append(...stepIntro(quarterLine(q), q.title || "Your quarter", d.goals.length ? "Read your goals. Tick off any milestone you've hit." : "No goals yet. Add one now, or skip."));
    d.goals.forEach((g) => {
      const card = h("div", {class: "goal-card"},
        h("h3", {class: "goal-title"}, h("span", {class: "goal-num", text: `${g.position}.`}), g.title),
        progressBar(g.progress.percent, g.title));
      if (g.milestones.length) {
        card.append(h("ul", {class: "milestones"}, g.milestones.map((ms, index) =>
          checkRow(`m-ms-${g.id}-${index}`, ms.done, ms.text, (done) => write(`/api/planner/goals/${g.id}`, {milestone_done: {index, done}}, {silent: true}).then(() => drawMorning(false))))));
      }
      box.append(card);
    });
    if (d.goals.length < 3) {
      const add = h("input", {class: "plan-field", type: "text", id: "m-add-goal", placeholder: "Add a goal", "aria-label": "Add a goal"});
      box.append(add);
      m.collect = async () => { if (add.value.trim()) { await write("/api/planner/goals", {title: add.value.trim()}, strict); add.value = ""; } };
    }
  } else if (step === "review") {
    const p = d.prev_week;
    box.append(...stepIntro(`Week ${p.week_number} review · ${shortDate(p.start)} to ${shortDate(p.end)}`, "How did last week go?", "Wins, lessons, one thing to improve. Skip if you'd rather do it later."));
    const done = p.targets.filter((t) => t.done).length;
    if (p.targets.length) box.append(h("p", {class: "plan-hint", text: `${done} of ${p.targets.length} weekly targets done.`}));
    const fields = [["review_wins", "Wins"], ["review_lessons", "Lessons"], ["review_improve", "What to improve"]].map(([key, label]) => {
      const node = h("textarea", {class: "plan-field", id: `m-${key}`, rows: 2, placeholder: label, "aria-label": label, maxlength: 4000});
      node.value = p.review[key.replace("review_", "")] || "";
      node.addEventListener("input", () => DIRTY.set(node, () => ({path: "/api/planner/week", body: {[key]: node.value.trim() || null, week_number: p.week_number}})));
      return [key, node];
    });
    box.append(h("div", {class: "plan-stack"}, fields.map(([, n]) => n)));
    m.collect = async () => {
      const body = {week_number: p.week_number};
      fields.forEach(([key, node]) => { const v = node.value.trim(); if (v !== (p.review[key.replace("review_", "")] || "")) body[key] = v || null; });
      if (Object.keys(body).length > 1) await write("/api/planner/week", body, strict);
    };
  } else if (step === "week") {
    const w = d.week;
    if (!w) {
      box.append(...stepIntro(quarterLine(q), "This week", q ? "The quarter isn't running this week. Skip ahead to today." : "No quarter yet. Skip ahead to today."));
    } else {
      box.append(...stepIntro(`Week ${w.week_number} of 13 · ${shortDate(w.start)} to ${shortDate(w.end)}`, "This week", "What has to happen this week to move your goals?"));
      box.append(weekTargetsBlock(d, true));
      const preview = h("textarea", {class: "plan-field", id: "m-preview", rows: 2, placeholder: "Weekly preview (optional)", "aria-label": "Weekly preview", maxlength: 4000});
      preview.value = w.preview || "";
      preview.addEventListener("input", () => DIRTY.set(preview, () => ({path: "/api/planner/week", body: {preview: preview.value.trim() || null, week_number: w.week_number}})));
      box.append(h("div", {class: "plan-section"}, preview));
      m.collect = async () => {
        const pending = $("m-wt-new");
        if (pending && pending.value.trim()) {
          const goal = $("m-wt-goal");
          await write("/api/planner/week/targets", {text: pending.value.trim(), week_number: w.week_number, goal_id: goal && goal.value ? Number(goal.value) : null}, strict);
          pending.value = "";
        }
        if (preview.value.trim() !== (w.preview || "")) await write("/api/planner/week", {preview: preview.value.trim() || null, week_number: w.week_number}, strict);
      };
    }
  } else if (step === "grateful" || step === "goal" || step === "great") {
    const conf = {
      grateful: ["Gratitude", "I'm grateful for", "One or two things. Small counts.", "area"],
      goal: ["Today's Goal", "What's the one thing today?", "If only this gets done, today was a win.", "input"],
      great: ["Last one", "What would make today great?", null, "input"],
    }[step];
    const node = conf[3] === "area"
      ? h("textarea", {class: "plan-field", id: `m-${step}`, rows: 4, "aria-labelledby": "morning-title"})
      : h("input", {class: "plan-field", id: `m-${step}`, type: "text", autocomplete: "off", "aria-labelledby": "morning-title"});
    node.value = d.day[step] || "";
    node.maxLength = 500;
    node.addEventListener("input", () => DIRTY.set(node, () => ({path: "/api/planner/day", body: {[step]: node.value.trim() || null}})));
    if (conf[3] !== "area") node.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); morningNext(); } });
    box.append(...stepIntro(conf[0], conf[1], conf[2]), node);
    m.collect = async () => { const v = node.value.trim(); if (v !== (d.day[step] || "")) await write("/api/planner/day", {[step]: v || null}, strict); };
    if (focusTitle) { setTimeout(() => node.focus({preventScroll: true}), 0); focusTitle = false; }
  } else if (step === "targets") {
    box.append(...stepIntro("Targets", "Three Targets for today", "Type one, or pick a weekly target or list item."));
    const rows = d.day.targets.map((t) => {
      const text = h("input", {class: "plan-field", type: "text", id: `m-t-${t.slot}`, placeholder: `Target ${t.slot}`, "aria-label": `Target ${t.slot}`});
      text.value = t.task || t.week_target_id ? "" : (t.text || "");
      const pick = targetPicker(d, t, "Or pick one");
      pick.id = `m-p-${t.slot}`;
      const goal = goalSelect(d.goals, t.goal_id);
      goal.id = `m-g-${t.slot}`;
      const blocks = blockEditor(t.time_blocks);
      const more = h("details", {class: "target-more", id: `m-more-${t.slot}`},
        h("summary", {text: t.time_blocks.length || t.goal_id ? `Goal and time · ${[t.goal_title, t.time_blocks.map(niceTime).join(", ")].filter(Boolean).join(" · ")}` : "Goal and time"}),
        h("div", {class: "plan-stack"}, d.goals.length ? goal : null, blocks.node));
      const card = h("div", {class: "goal-card plan-stack"}, h("p", {class: "goal-sub", text: `Target ${t.slot}`}), text, pick, more);
      text.maxLength = 500;
      return {t, text, pick, goal, blocks, card, initialText: text.value.trim(), initialPick: pick.value};
    });
    const pickers = rows.map((r) => r.pick);
    rows.forEach((r) => {
      r.pick.addEventListener("change", () => { r.pick.dataset.touched = "1"; if (r.pick.value) r.text.value = ""; syncPickers(pickers); });
      r.text.addEventListener("input", () => { r.text.dataset.touched = "1"; if (r.text.value.trim() && r.pick.value) { r.pick.value = ""; syncPickers(pickers); } });
      box.append(r.card);
    });
    syncPickers(pickers);
    m.collect = async () => {
      for (const r of rows) {
        const t = r.t;
        const body = {};
        const touched = r.pick.dataset.touched === "1" || r.text.dataset.touched === "1";
        if (touched) {
          const typed = r.text.value.trim();
          if (!typed && r.pick.value) {
            if (r.pick.value !== r.initialPick) Object.assign(body, pickerBody(d, r.pick.value) || {});
          } else if (typed) {
            if (typed !== r.initialText || r.initialPick) Object.assign(body, {text: typed, task_id: null, week_target_id: null});
          } else if (!t.empty) {
            await write(`/api/planner/day/targets/${t.slot}/clear`, {}, strict);
            continue;
          } else continue;
        } else if (t.empty) continue;
        if (d.goals.length && String(t.goal_id || "") !== r.goal.value) body.goal_id = r.goal.value ? Number(r.goal.value) : null;
        if (r.blocks.changed()) body.time_blocks = r.blocks.value();
        if (Object.keys(body).length) await write(`/api/planner/day/targets/${t.slot}`, body, strict);
      }
    };
  } else if (step === "done") {
    const day = d.day;
    const filled = day.targets.filter((t) => !t.empty);
    box.append(...stepIntro(longDate(d.date), "You're set.", "Here's today. Your Targets are marked on the list too."));
    const items = [];
    if (day.goal) items.push(h("li", {}, h("span", {class: "label", text: "Today's Goal"}), day.goal));
    filled.forEach((t) => items.push(h("li", {}, h("span", {class: "label", text: `Target ${t.slot}${t.time_blocks.length ? ` · ${t.time_blocks.map(niceTime).join(", ")}` : ""}`}), stripTag(t.text))));
    if (day.great) items.push(h("li", {}, h("span", {class: "label", text: "Make today great"}), day.great));
    box.append(items.length ? h("ul", {class: "summary-list"}, items) : h("p", {class: "empty", text: "Nothing set. That's fine; the list is still there."}));
    m.collect = async () => { await write("/api/planner/day", {morning_done: true}, strict); };
  }
  for (const [id, value] of Object.entries(carry)) {
    const n = $(id);
    if (!n || id === "m-wt-new") continue;
    if (n.tagName === "DETAILS") n.open = value === "open";
    else if (n.type !== "checkbox") n.value = value;
  }
  if (keepId && $(keepId)) $(keepId).focus({preventScroll: true});
  else if (focusTitle && $("morning-title")) $("morning-title").focus({preventScroll: true});
  if (focusTitle) $("morning").scrollTop = 0;
}

async function morningNext(skip = false) {
  const m = S.morning;
  if (!m || S.busy) return;
  S.busy = true;
  $("morning-next").disabled = true;
  try {
    if (!skip && m.collect) await m.collect();
    await S.queue;
    if (!skip) for (const n of [...DIRTY.keys()]) if ($("morning-step").contains(n)) DIRTY.delete(n);
    if (m.steps[m.i] === "done") {
      S.busy = false;
      S.morning = null;
      setMorningOpen(false);
      S.view = "today";
      history.replaceState(null, "", "#today");
      showToast("Morning plan done. Have a great day.");
      load();
      return;
    }
    S.data = await api("/api/planner");
    m.i = Math.min(m.i + 1, m.steps.length - 1);
    drawMorning(true);
  } catch (error) {
    // Stay on this step with the typed text intact. write() already explained its own failures.
    if (!error.shown) showToast(friendly(error.message), null, true);
  } finally {
    S.busy = false;
    $("morning-next").disabled = false;
  }
}

function morningBack() {
  const m = S.morning;
  if (!m || m.i === 0 || S.busy) return;
  m.i -= 1;
  drawMorning(true);
}

// ---------- boot ----------

function onKey(event) {
  const tag = (event.target && event.target.tagName) || "";
  const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(tag) || (event.target && event.target.isContentEditable);
  if (event.key === "Escape" && S.morning && !typing) { event.preventDefault(); closeMorning(); return; }
  if (typing || event.metaKey || event.ctrlKey || event.altKey) return;
  if ((event.key === "u" || event.key === "U") && S.undoId) { event.preventDefault(); undo(); }
}

function tabKeys(event) {
  const order = ["today", "week", "quarter"];
  const at = order.indexOf(S.view);
  if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
    event.preventDefault();
    const next = order[(at + (event.key === "ArrowRight" ? 1 : 2)) % 3];
    setView(next);
    $(`tab-${next}`).focus();
  }
}

function boot() {
  document.querySelectorAll(".plan-tab").forEach((tab) => tab.addEventListener("click", () => setView(tab.dataset.view)));
  $("plan-tabs").addEventListener("keydown", tabKeys);
  $("toast-undo").addEventListener("click", undo);
  $("morning-next").addEventListener("click", () => morningNext(false));
  $("morning-skip").addEventListener("click", () => morningNext(true));
  $("morning-back").addEventListener("click", morningBack);
  $("morning-close").addEventListener("click", closeMorning);
  document.addEventListener("keydown", onKey);
  window.addEventListener("pagehide", flushDirty);
  const hash = (location.hash || "").slice(1);
  S.view = ["today", "week", "quarter"].includes(hash) ? hash : "today";
  load().then(() => {
    if (hash === "morning" && S.data) startMorning();
    if (hash === "reflect" && $("reflection")) $("reflection").scrollIntoView({block: "start"});
  });
  window.addEventListener("hashchange", () => {
    const next = (location.hash || "").slice(1);
    if (next === "morning") { if (!S.morning && S.data) startMorning(); return; }
    if (S.morning) { S.morning = null; setMorningOpen(false); }
    if (["today", "week", "quarter"].includes(next) && next !== S.view) setView(next, false);
  });
  const dayTurned = () => S.data && isoDay(new Date()) !== S.data.today;
  setInterval(() => {
    if (dayTurned() && !S.morning && document.visibilityState === "visible") { flushDirty(); S.date = null; S.week = null; load(); }
  }, 60000);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") { flushDirty(); return; }
    if (dayTurned() && !S.morning) { flushDirty(); S.date = null; S.week = null; load(); return; }
    if (!S.morning && !document.querySelector(".plan-view :focus") && !S.openTarget && !S.editGoal) {
      if (S.date && S.data && S.date === S.data.today) S.date = null;
      load();
    }
  });
}

boot();
