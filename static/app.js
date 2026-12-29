/* Showtimes.lb: client-side filters, day tabs and the offline cache.
   Pages work without this file; it only hides/shows what the HTML already has. */
(function () {
  "use strict";

  var params = new URLSearchParams(location.search);
  var FILTER_KEYS = ["city", "cinema", "film", "format", "lang", "upcoming"];

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  /* ---------- past times ---------- */
  function markPast() {
    var now = Date.now();
    $$(".stub[data-ts]").forEach(function (s) {
      s.classList.toggle("is-past", Number(s.dataset.ts) < now);
    });
  }

  /* ---------- showtime filters (showtimes, movie and cinema pages) ---------- */
  function readFilters(panel) {
    var f = {};
    FILTER_KEYS.forEach(function (k) {
      var el = panel && panel.querySelector('[name="' + k + '"]');
      if (!el) el = $('[name="' + k + '"][data-standalone]');
      if (!el) return;
      f[k] = el.type === "checkbox" ? (el.checked ? "1" : "") : el.value;
    });
    return f;
  }

  function writeUrl(f) {
    var p = new URLSearchParams(location.search);
    FILTER_KEYS.forEach(function (k) { if (f[k]) p.set(k, f[k]); else p.delete(k); });
    var qs = p.toString();
    history.replaceState(null, "", location.pathname + (qs ? "?" + qs : "") + location.hash);
    // keep filters when hopping between days on the showtimes page
    $$("[data-days] a.day").forEach(function (a) {
      var base = a.getAttribute("href").split("?")[0];
      var keep = new URLSearchParams(qs);
      keep.delete("upcoming");
      a.setAttribute("href", base + (keep.toString() ? "?" + keep.toString() : ""));
    });
  }

  function applyShowFilters() {
    var panel = $("[data-filters]");
    var f = readFilters(panel);
    var now = Date.now();
    var shownStubs = 0, shownFilms = {};

    $$(".screening").forEach(function (film) {
      var filmOk = !f.film || film.dataset.film === f.film;
      var anyRow = false;
      $$(".row", film).forEach(function (row) {
        var rowOk = filmOk && (!f.city || row.dataset.city === f.city) && (!f.cinema || row.dataset.cinema === f.cinema);
        var anyStub = false;
        $$(".stub", row).forEach(function (s) {
          var ok = rowOk &&
            (!f.format || s.dataset.format === f.format) &&
            (!f.lang || s.dataset.lang === f.lang) &&
            (!f.upcoming || Number(s.dataset.ts) >= now);
          s.hidden = !ok;
          if (ok) { anyStub = true; if (!s.closest("[data-day][hidden]")) shownStubs++; }
        });
        row.hidden = !anyStub;
        if (anyStub) anyRow = true;
      });
      film.hidden = !anyRow;
      if (anyRow && !film.closest("[data-day][hidden]")) shownFilms[film.dataset.film] = 1;
    });

    var active = FILTER_KEYS.filter(function (k) { return f[k]; }).length;
    var badge = $("[data-active-count]");
    if (badge) { badge.textContent = active; badge.hidden = !active; }
    $$("[data-reset]").forEach(function (b) { b.hidden = !active && !b.closest("[data-empty]"); });

    var empty = $("[data-list] [data-empty]");
    if (empty) empty.hidden = Object.keys(shownFilms).length > 0;
    var summary = $("[data-summary]");
    if (summary && active) {
      var n = Object.keys(shownFilms).length;
      summary.textContent = shownStubs + " screening" + (shownStubs === 1 ? "" : "s") + " of " + n + " film" + (n === 1 ? "" : "s") + " match";
    } else if (summary && summary.dataset.original) {
      summary.textContent = summary.dataset.original;
    }
    writeUrl(f);
  }

  function initShowFilters() {
    var panel = $("[data-filters]");
    var standalone = $$("[data-standalone]");
    if (!panel && !standalone.length) return;
    var summary = $("[data-summary]");
    if (summary) summary.dataset.original = summary.textContent;

    $$("select, input", panel || document).concat(standalone).forEach(function (el) {
      if (FILTER_KEYS.indexOf(el.name) < 0) return;
      var v = params.get(el.name);
      if (v) {
        if (el.type === "checkbox") el.checked = v === "1";
        else if ($$("option", el).some(function (o) { return o.value === v; })) el.value = v;
      }
      el.addEventListener("change", applyShowFilters);
    });
    $$("[data-reset]").forEach(function (b) {
      b.addEventListener("click", function () {
        $$("select", panel || document).forEach(function (s) { s.value = ""; });
        $$('input[type="checkbox"]', document).forEach(function (c) { c.checked = false; });
        applyShowFilters();
      });
    });
    if (panel && window.matchMedia("(min-width: 760px)").matches) panel.open = true;
    if (panel && FILTER_KEYS.some(function (k) { return params.get(k); })) panel.open = true;
    applyShowFilters();
  }

  /* ---------- the real "today" ----------
     Pages are built ahead of time, so "Today" is whatever day the last update ran. If that was
     before today in Beirut, drop the past days, relabel the tabs, and leave a past day's page. */
  function beirutDate(offsetDays) {
    var d = new Date(Date.now() + (offsetDays || 0) * 864e5);
    return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Beirut" }).format(d);   // YYYY-MM-DD
  }

  function fixStaleDays() {
    var today = beirutDate(0), tomorrow = beirutDate(1);
    var nav = $("[data-days]");
    if (nav && nav.dataset.day && nav.dataset.day < today) {
      var tabs = $$("a.day[data-date]", nav).filter(function (a) { return a.dataset.date >= today; });
      if (tabs.length) {
        location.replace(tabs[0].getAttribute("href").split("?")[0] + location.search);
        return true;
      }
    }
    $$("a.day[data-date], button[data-day-tab]").forEach(function (el) {
      var date = el.dataset.date || el.dataset.dayTab;
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return;
      if (date < today) {
        var block = el.dataset.dayTab && $('[data-day="' + date + '"]');
        if (block) block.remove();
        el.remove();
        return;
      }
      var name = $(".day__name", el);
      if (!name) return;
      name.textContent = date === today ? "Today" : date === tomorrow ? "Tomorrow"
        : new Date(date + "T12:00:00Z").toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" });
    });
    // movie + cinema pages: if the day that was open is gone, open the first one left
    $$(".days").forEach(function (n) {
      var first = $("[data-day-tab]", n);
      if (first && first.dataset.dayTab !== "all" && !$("[data-day-tab].day--on", n)) {
        first.classList.add("day--on");
        var block = $('[data-day="' + first.dataset.dayTab + '"]');
        if (block) block.hidden = false;
      }
    });
    var h1 = $("[data-day-title]");
    if (h1 && nav && nav.dataset.day === today && !/today/.test(h1.textContent)) {
      h1.textContent = "What's on today";
      document.title = document.title.replace(/^[^:]+:/, "Today:");
    }
    return false;
  }

  /* ---------- day tabs inside a page (movie + cinema pages) ---------- */
  function initDayTabs() {
    var tabs = $$("[data-day-tab]");
    if (!tabs.length) return;
    function show(day) {
      tabs.forEach(function (t) {
        var on = t.dataset.dayTab === day;
        t.classList.toggle("day--on", on);
        t.setAttribute("aria-pressed", on ? "true" : "false");
      });
      $$("[data-day]").forEach(function (b) { b.hidden = !(day === "all" || b.dataset.day === day); });
      var p = new URLSearchParams(location.search);
      if (day && day !== tabs[0].dataset.dayTab) p.set("day", day); else p.delete("day");
      var qs = p.toString();
      history.replaceState(null, "", location.pathname + (qs ? "?" + qs : ""));
      if ($("[data-filters]") || $("[data-standalone]")) applyShowFilters();
    }
    tabs.forEach(function (t) { t.addEventListener("click", function () { show(t.dataset.dayTab); }); });
    var wanted = params.get("day");
    if (wanted && tabs.some(function (t) { return t.dataset.dayTab === wanted; })) show(wanted);
  }

  /* ---------- movie poster grid ---------- */
  function initGridTools() {
    var tools = $("[data-grid-tools]");
    var grid = $("[data-grid]");
    if (!tools || !grid) return;
    var q = $('[name="q"]', tools), genre = $('[name="genre"]', tools), sort = $('[name="sort"]', tools);
    if (params.get("q")) q.value = params.get("q");
    if (genre && params.get("genre")) genre.value = params.get("genre");
    if (params.get("sort")) sort.value = params.get("sort");

    function apply() {
      var text = q.value.trim().toLowerCase();
      var g = genre ? genre.value : "";
      var items = $$(".poster", grid);
      var shown = 0;
      items.forEach(function (li) {
        var ok = (!text || li.dataset.title.indexOf(text) >= 0) && (!g || li.dataset.genres.split("|").indexOf(g) >= 0);
        li.hidden = !ok;
        if (ok) shown++;
      });
      var by = sort.value;
      items.sort(function (a, b) {
        if (by === "az") return a.dataset.az.localeCompare(b.dataset.az);
        if (by === "soon") return Number(a.dataset.next) - Number(b.dataset.next);
        return Number(b.dataset.count) - Number(a.dataset.count);
      }).forEach(function (li) { grid.appendChild(li); });
      var empty = $("[data-empty]");
      if (empty) empty.hidden = shown > 0;
      var p = new URLSearchParams();
      if (text) p.set("q", text);
      if (g) p.set("genre", g);
      if (by !== "popular") p.set("sort", by);
      history.replaceState(null, "", location.pathname + (p.toString() ? "?" + p : ""));
    }
    [q, genre, sort].forEach(function (el) { if (el) el.addEventListener("input", apply); });
    apply();
  }

  /* ---------- chip filters (cinemas, coming soon) ---------- */
  function initChipFilters() {
    var groups = $$("[data-chipfilter]");
    if (!groups.length) return;
    var state = {};
    function apply() {
      var shown = 0;
      $$("[data-grid] .venue, [data-grid] .poster").forEach(function (item) {
        var ok = groups.every(function (g) {
          var key = g.dataset.chipfilter, want = state[key];
          if (!want) return true;
          var have = item.dataset[key] || "";
          return g.dataset.match === "contains" ? have.split("|").indexOf(want) >= 0 : have === want;
        });
        item.hidden = !ok;
        if (ok) shown++;
      });
      $$("[data-month]").forEach(function (m) { m.hidden = !$$(".poster:not([hidden])", m).length; });
      var empty = $("[data-empty]");
      if (empty) empty.hidden = shown > 0;
    }
    groups.forEach(function (g) {
      var key = g.dataset.chipfilter;
      var chips = $$(".chip", g);
      function pick(v) {
        state[key] = v;
        chips.forEach(function (c) { c.classList.toggle("chip--on", c.dataset.value === v); c.setAttribute("aria-pressed", c.dataset.value === v); });
        var p = new URLSearchParams(location.search);
        if (v) p.set(key, v); else p.delete(key);
        history.replaceState(null, "", location.pathname + (p.toString() ? "?" + p : ""));
        apply();
      }
      chips.forEach(function (c) { c.addEventListener("click", function () { pick(c.dataset.value); }); });
      var initial = params.get(key);
      if (initial && chips.some(function (c) { return c.dataset.value === initial; })) pick(initial);
    });
    apply();
  }

  /* ---------- new / classic design ---------- */
  function initDesignToggle() {
    var btn = $("[data-design-toggle]"), css = document.getElementById("design-css");
    if (!btn || !css) return;
    var root = document.documentElement, meta = $('meta[name="theme-color"]');
    if (!css.dataset.new) css.dataset.new = css.getAttribute("href");
    function show(classic) {
      css.setAttribute("href", classic ? css.dataset.classic : css.dataset.new);
      if (classic) root.dataset.design = "classic"; else delete root.dataset.design;
      if (meta) meta.content = classic ? "#151729" : "#ffffff";
      btn.textContent = classic ? "New look" : "Classic look";
      btn.setAttribute("aria-label", classic ? "Switch to the new design" : "Switch to the classic design");
    }
    show(root.dataset.design === "classic");
    btn.addEventListener("click", function () {
      var classic = root.dataset.design !== "classic";
      try { if (classic) localStorage.setItem("design", "classic"); else localStorage.removeItem("design"); } catch (e) {}
      show(classic);
    });
  }

  /* ---------- offline cache ---------- */
  function initServiceWorker() {
    if (!("serviceWorker" in navigator) || location.protocol === "file:") return;
    navigator.serviceWorker.register((document.documentElement.dataset.root || "./") + "sw.js").catch(function () {});
  }

  document.addEventListener("DOMContentLoaded", function () {
    if (fixStaleDays()) return;
    markPast();
    initDayTabs();
    initShowFilters();
    initGridTools();
    initChipFilters();
    initDesignToggle();
    initServiceWorker();
    setInterval(function () { markPast(); if ($("[data-filters]") || $("[data-standalone]")) applyShowFilters(); }, 60000);
  });
})();
