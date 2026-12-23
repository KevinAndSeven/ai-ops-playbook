/* Shared top bar behavior for The Get After It List.
   The bar markup is rendered by the server (app.py render_topbar), the same on every page:
   the header, then the tab nav as its next sibling. On phones the nav is the bottom tab bar.
   This file wires the theme toggle (System, Light, Dark, saved as "gai-theme"),
   keeps the date pill current, and lets a page tune one tab.
   Loaded right after the bar, so it runs before the page paints. */
(function () {
  "use strict";
  if (window.gailNav) return;

  var THEME_KEY = "gai-theme";
  var MODES = ["system", "light", "dark"];
  var LABELS = { system: "System", light: "Light", dark: "Dark" };
  var root = document.documentElement;

  function bar() { return document.querySelector("header.app-topbar"); }
  /* The tab nav is a sibling of the header (a direct child of body), not inside it. */
  function tabs() { return document.querySelector(".app-tabs"); }
  function tab(id) { return document.querySelector('.app-tabs .app-tab[data-tab="' + String(id).replace(/[^a-z]/g, "") + '"]'); }

  function readMode() {
    var saved = null;
    try { saved = window.localStorage.getItem(THEME_KEY); } catch (error) { saved = null; }
    return saved === "light" || saved === "dark" ? saved : "system";
  }

  function applyMode(mode) {
    if (mode === "light" || mode === "dark") root.setAttribute("data-theme", mode);
    else root.removeAttribute("data-theme");
    var button = document.getElementById("theme-toggle");
    if (!button) return;
    var text = "Appearance: " + LABELS[mode];
    button.setAttribute("data-mode", mode);
    button.setAttribute("aria-label", text);
    button.setAttribute("title", text);
  }

  function saveMode(mode) {
    try {
      if (mode === "system") window.localStorage.removeItem(THEME_KEY);
      else window.localStorage.setItem(THEME_KEY, mode);
    } catch (error) { /* private mode: the choice lasts for this page only */ }
  }

  function cycleMode() {
    var next = MODES[(MODES.indexOf(readModeFromPage()) + 1) % MODES.length];
    saveMode(next);
    applyMode(next);
  }

  function readModeFromPage() {
    var value = root.getAttribute("data-theme");
    return value === "light" || value === "dark" ? value : "system";
  }

  function setDate() {
    var node = document.getElementById("app-topbar-date");
    if (!node) return;
    try {
      var parts = new Intl.DateTimeFormat("en-US", {
        timeZone: "America/New_York", weekday: "short", month: "short", day: "numeric",
      }).formatToParts(new Date());
      var pick = function (type) {
        for (var i = 0; i < parts.length; i += 1) if (parts[i].type === type) return parts[i].value;
        return "";
      };
      var text = pick("weekday") + ", " + pick("month") + " " + pick("day");
      if (text.length > 6) node.textContent = text;
    } catch (error) { /* keep the date the server wrote */ }
  }

  /* From 720px up the tabs are drawn inside the bar, in the free space between the app name
     and the date and theme controls, exactly where they sat when the nav was a flex child of
     the header. nav.css centers the nav on the page. This sets the small sideways shift that
     accounts for the name and the controls having different widths.
     Phones: the nav is the fixed bottom tab bar and needs no shift. */
  function fitTabs() {
    var strip = tabs();
    var header = bar();
    if (!strip || !header) return;
    var wide = !window.matchMedia || window.matchMedia("(min-width: 720px)").matches;
    var name = header.querySelector(".app-topbar-name");
    var end = header.querySelector(".app-topbar-end");
    if (!wide || !name || !end || !window.getComputedStyle) {
      strip.style.removeProperty("--app-tabs-shift");
      return;
    }
    var style = window.getComputedStyle(header);
    var left = parseFloat(style.paddingLeft) || 0;
    var right = parseFloat(style.paddingRight) || 0;
    var shift = (left - right + name.getBoundingClientRect().width - end.getBoundingClientRect().width) / 2;
    strip.style.setProperty("--app-tabs-shift", (Math.round(shift * 100) / 100) + "px");
  }

  // Swap the wordmark only when the large title scrolls under the glass.
  function condenseTitle() {
    var title = document.querySelector("h1");
    var name = document.querySelector(".app-topbar-name");
    if (!title || !name || !window.IntersectionObserver) return;
    var brand = name.textContent;
    var header = bar();
    var observer = new IntersectionObserver(function (entries) {
      var entry = entries[0];
      var small = !entry.isIntersecting && entry.boundingClientRect.top < header.offsetHeight;
      if (header.classList.contains("is-compact") === small) return;
      header.classList.toggle("is-compact", small);
      name.textContent = small ? title.textContent.trim() : brand;
      fitTabs();
    }, {rootMargin: "-" + header.offsetHeight + "px 0px 0px 0px", threshold: 0});
    observer.observe(title);
  }

  // Keep keyboard navigation inside an open team detail sheet.
  function sheetKeys(event) {
    if (event.key !== "Tab" || !document.body.classList.contains("sheet-open")) return;
    var sheet = document.querySelector(".panel:not([hidden]), .org-panel:not([hidden])");
    if (!sheet) return;
    var buttons = sheet.querySelectorAll("button:not(:disabled):not([hidden]), a[href]");
    var first = buttons[0];
    var last = buttons[buttons.length - 1];
    if (!first) return;
    if (document.activeElement === (event.shiftKey ? first : last) || !sheet.contains(document.activeElement)) {
      event.preventDefault();
      (event.shiftKey ? last : first).focus();
    }
  }

  function start() {
    document.addEventListener("keydown", sheetKeys);
    document.addEventListener("DOMContentLoaded", condenseTitle);
    applyMode(readMode());
    setDate();
    fitTabs();
    var button = document.getElementById("theme-toggle");
    if (button) button.addEventListener("click", cycleMode);
    window.addEventListener("resize", fitTabs);
    window.addEventListener("load", fitTabs);
    window.addEventListener("storage", function (event) {
      if (event.key === THEME_KEY) applyMode(readMode());
    });
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible") { setDate(); fitTabs(); }
    });
  }

  window.gailNav = {
    /* Pages may tune one tab, for example Today points Plan at the morning plan while it is due. */
    setTab: function (id, options) {
      var link = tab(id);
      if (!link || !options) return;
      if (typeof options.href === "string" && options.href.charAt(0) === "/") link.setAttribute("href", options.href);
      if (typeof options.title === "string") {
        if (options.title) link.title = options.title;
        else link.removeAttribute("title");
      }
      if (typeof options.due === "boolean") link.classList.toggle("is-due", options.due);
      fitTabs();
    },
    height: function () { var node = bar(); return node ? Math.round(node.getBoundingClientRect().height) : 0; },
    theme: function () { return readModeFromPage(); },
  };

  start();
})();
