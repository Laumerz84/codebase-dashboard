/* Live working-now polling for sidebar/table dots and the Home Working now box (PAGES 3.2, R21, R26, R40). */
(function () {
  "use strict";

  var POLL_MS = 20000;
  var inFlight = false;
  var lastFetchAt = 0;
  var currentCids = null;

  function formatMeta(item) {
    var parts = [];
    if (item.changed_files > 0) {
      parts.push(item.changed_files === 1 ? "1 file changing" : item.changed_files + " files changing");
    }
    if (item.sessions_active > 0) {
      parts.push(item.sessions_active === 1 ? "1 session" : item.sessions_active + " sessions");
    }
    if (parts.length === 0) {
      parts.push("active");
    }
    return parts.join(" \u00b7 ");
  }

  function formatAge(ts, nowSec) {
    if (ts === null || ts === undefined) return "active now";
    var num = Number(ts);
    if (!Number.isFinite(num) || num <= 0) return "active now";
    var diff = Math.max(0, nowSec - num);
    if (diff < 60) return "just now";
    if (diff < 3600) {
      var m = Math.floor(diff / 60);
      return m === 1 ? "1 min ago" : m + " mins ago";
    }
    if (diff < 86400) {
      var h = Math.floor(diff / 3600);
      return h === 1 ? "1 hour ago" : h + " hours ago";
    }
    var d = Math.floor(diff / 86400);
    return d === 1 ? "1 day ago" : d + " days ago";
  }

  function updateDots(codebases) {
    var dots = document.querySelectorAll("[data-live-dot]");
    for (var i = 0; i < dots.length; i++) {
      var el = dots[i];
      var cid = el.getAttribute("data-live-dot");
      var entry = cid && codebases ? codebases[cid] : null;
      var active = !!(entry && entry.active);
      el.classList.toggle("on", active);
      if (active) {
        el.setAttribute("title", "Working now");
      } else {
        el.removeAttribute("title");
      }
    }
  }

  function sameCidOrder(a, b) {
    if (!a || !b || a.length !== b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (a[i] !== b[i]) return false;
    }
    return true;
  }

  function makeRow(item, nowSec) {
    var a = document.createElement("a");
    a.className = "ag-live-row";
    a.href = "/c/" + encodeURIComponent(item.cid);
    a.setAttribute("data-live-cid", item.cid);

    var dot = document.createElement("span");
    dot.className = "live-dot on";

    var nameEl = document.createElement("span");
    nameEl.className = "ag-live-name";
    nameEl.textContent = item.name;
    nameEl.title = item.name;

    var metaText = formatMeta(item);
    var metaEl = document.createElement("span");
    metaEl.className = "ag-live-meta";
    metaEl.textContent = metaText;
    metaEl.title = metaText;

    var ageEl = document.createElement("span");
    ageEl.className = "ag-live-age";
    ageEl.textContent = formatAge(item.last_change_ts, nowSec);

    a.appendChild(dot);
    a.appendChild(nameEl);
    a.appendChild(metaEl);
    a.appendChild(ageEl);
    return a;
  }

  function updateRowInPlace(row, item, nowSec) {
    var nameEl = row.querySelector(".ag-live-name");
    if (nameEl && nameEl.textContent !== item.name) {
      nameEl.textContent = item.name;
      nameEl.title = item.name;
    }
    var metaText = formatMeta(item);
    var metaEl = row.querySelector(".ag-live-meta");
    if (metaEl && metaEl.textContent !== metaText) {
      metaEl.textContent = metaText;
      metaEl.title = metaText;
    }
    var ageText = formatAge(item.last_change_ts, nowSec);
    var ageEl = row.querySelector(".ag-live-age");
    if (ageEl && ageEl.textContent !== ageText) {
      ageEl.textContent = ageText;
    }
  }

  function renderWorkingNow(codebases, atTs) {
    var box = document.getElementById("working-now");
    if (!box) return;

    var nowSec = (typeof atTs === "number" && Number.isFinite(atTs)) ? atTs : (Date.now() / 1000);
    var active = [];
    if (codebases && typeof codebases === "object") {
      Object.keys(codebases).forEach(function (cid) {
        var info = codebases[cid];
        if (info && info.active) {
          active.push({
            cid: cid,
            name: String(info.name || cid),
            changed_files: Math.max(0, parseInt(info.changed_files, 10) || 0),
            sessions_active: Math.max(0, parseInt(info.sessions_active, 10) || 0),
            last_change_ts: info.last_change_ts
          });
        }
      });
    }

    active.sort(function (a, b) {
      var cmp = a.name.toLowerCase().localeCompare(b.name.toLowerCase());
      if (cmp !== 0) return cmp;
      return a.cid < b.cid ? -1 : (a.cid > b.cid ? 1 : 0);
    });

    if (active.length === 0) {
      if (!currentCids || currentCids.length !== 0 || !box.querySelector(".ag-empty")) {
        var emptyEl = document.createElement("div");
        emptyEl.className = "ag-empty";
        emptyEl.textContent = "Nothing is being edited right now.";
        box.replaceChildren(emptyEl);
        currentCids = [];
      }
    } else {
      var nextCids = active.map(function (item) { return item.cid; });
      if (sameCidOrder(currentCids, nextCids) && box.children.length === active.length) {
        for (var i = 0; i < active.length; i++) {
          updateRowInPlace(box.children[i], active[i], nowSec);
        }
      } else {
        var frag = document.createDocumentFragment();
        for (var j = 0; j < active.length; j++) {
          frag.appendChild(makeRow(active[j], nowSec));
        }
        box.replaceChildren(frag);
        currentCids = nextCids;
      }
    }

    var ticks = parseInt(box.getAttribute("data-live-ticks") || "0", 10);
    if (!Number.isFinite(ticks)) ticks = 0;
    box.setAttribute("data-live-ticks", String(ticks + 1));
  }

  async function refresh() {
    if (inFlight) return;
    if (!window.cs || typeof window.cs.get !== "function") return;
    inFlight = true;
    try {
      var data = await window.cs.get("/api/live");
      lastFetchAt = Date.now();
      if (data && typeof data === "object") {
        var cbs = (data.codebases && typeof data.codebases === "object") ? data.codebases : {};
        updateDots(cbs);
        renderWorkingNow(cbs, data.at);
      }
    } finally {
      inFlight = false;
    }
  }

  if (document.visibilityState !== "hidden") {
    refresh();
  }

  setInterval(function () {
    if (document.visibilityState !== "hidden") {
      refresh();
    }
  }, POLL_MS);

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState !== "hidden" && (Date.now() - lastFetchAt) >= POLL_MS) {
      refresh();
    }
  });
})();
