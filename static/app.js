/* Codestats shared client helpers and attribute-driven UI behaviors (CONTRACTS 14). */
(function () {
  "use strict";

  var toastTimer = null;

  function toast(text, kind) {
    var el = document.getElementById("toast");
    if (!el) return;
    el.textContent = text ? String(text) : "";
    var cls = "toast show";
    if (kind === "ok") cls += " ok";
    else if (kind === "err" || kind === "error") cls += " err";
    el.className = cls;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      el.className = "toast";
    }, 4000);
  }

  function encodeFields(fields) {
    var params = new URLSearchParams();
    if (!fields) return params.toString();
    if (fields instanceof URLSearchParams) return fields.toString();
    if (typeof FormData !== "undefined" && fields instanceof FormData) {
      fields.forEach(function (val, key) {
        params.append(key, val == null ? "" : String(val));
      });
      return params.toString();
    }
    Object.keys(fields).forEach(function (key) {
      var val = fields[key];
      if (val === undefined || val === null) return;
      if (Array.isArray(val)) {
        val.forEach(function (v) { params.append(key, String(v)); });
      } else {
        params.append(key, String(val));
      }
    });
    return params.toString();
  }

  async function get(url) {
    try {
      var res = await fetch(url, {
        method: "GET",
        headers: { "Accept": "application/json" }
      });
      if (!res.ok) return null;
      return await res.json();
    } catch (e) {
      return null;
    }
  }

  async function post(url, fields) {
    try {
      var res = await fetch(url, {
        method: "POST",
        headers: {
          "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
          "X-Codestats": "1",
          "Accept": "application/json"
        },
        body: encodeFields(fields)
      });
      var data = null;
      try {
        data = await res.json();
      } catch (e) {
        data = null;
      }
      if (data && typeof data === "object") {
        if (!res.ok && data.ok === undefined) {
          return Object.assign({ ok: false, error: data.error || ("Error " + res.status) }, data);
        }
        return data;
      }
      if (res.ok) return { ok: true };
      return { ok: false, error: "Request failed (" + res.status + ")." };
    } catch (e) {
      return { ok: false, error: "Could not reach the server." };
    }
  }

  window.cs = { get: get, post: post, toast: toast };

  /* ---- Theme toggle (R26) ---- */

  function toggleTheme() {
    var cur = document.documentElement.getAttribute("data-theme");
    var next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try {
      localStorage.setItem("codestats-theme", next);
    } catch (e) {}
    document.dispatchEvent(new CustomEvent("codestats:theme", { detail: { theme: next } }));
  }

  /* ---- Table sorting (CONTRACTS 14, R26) ---- */

  function parseCellSort(td) {
    if (!td) return { missing: true, num: NaN, text: "" };
    var hasV = td.hasAttribute("data-v");
    var raw = (hasV ? td.getAttribute("data-v") : td.textContent).trim();
    if (
      raw === "" ||
      raw === "\u2013" ||
      raw === "None" ||
      raw === "null" ||
      raw === "NaN" ||
      raw === "-inf" ||
      raw === "-Infinity" ||
      raw === "inf" ||
      raw === "Infinity" ||
      (!hasV && raw === "-")
    ) {
      return { missing: true, num: NaN, text: "" };
    }
    if (hasV) {
      var n = Number(raw);
      if (Number.isFinite(n)) return { missing: false, num: n, text: raw };
      return { missing: false, num: NaN, text: raw };
    }
    if (/^-?\d[\d,]*(?:\.\d+)?%?$/.test(raw)) {
      var cleaned = raw.replace(/,/g, "").replace(/%$/, "");
      var pn = Number(cleaned);
      if (Number.isFinite(pn)) return { missing: false, num: pn, text: raw };
    }
    return { missing: false, num: NaN, text: raw };
  }

  function sortTable(table, colIdx, dir, persist) {
    var tbody = table.tBodies && table.tBodies[0];
    if (!tbody) return;
    var allRows = Array.prototype.slice.call(tbody.rows);
    var dataRows = [];
    var tailRows = [];

    allRows.forEach(function (tr, i) {
      if (
        tr.hasAttribute("data-pad") ||
        tr.classList.contains("pad-row") ||
        tr.classList.contains("tbl-empty")
      ) {
        tailRows.push(tr);
      } else {
        dataRows.push({ tr: tr, idx: i, val: parseCellSort(tr.cells[colIdx]) });
      }
    });

    var sign = dir === "desc" ? -1 : 1;
    dataRows.sort(function (a, b) {
      if (a.val.missing && b.val.missing) return a.idx - b.idx;
      if (a.val.missing) return 1;
      if (b.val.missing) return -1;
      var cmp;
      if (Number.isFinite(a.val.num) && Number.isFinite(b.val.num)) {
        cmp = a.val.num - b.val.num;
      } else {
        cmp = a.val.text.localeCompare(b.val.text, undefined, { numeric: true, sensitivity: "base" });
      }
      if (cmp !== 0) return cmp * sign;
      return a.idx - b.idx;
    });

    var frag = document.createDocumentFragment();
    dataRows.forEach(function (item) { frag.appendChild(item.tr); });
    tailRows.forEach(function (tr) { frag.appendChild(tr); });
    tbody.appendChild(frag);

    var ths = table.querySelectorAll("thead th");
    for (var j = 0; j < ths.length; j++) {
      if (j === colIdx) {
        ths[j].setAttribute("data-dir", dir);
        ths[j].setAttribute("aria-sort", dir === "asc" ? "ascending" : "descending");
      } else {
        ths[j].removeAttribute("data-dir");
        ths[j].removeAttribute("aria-sort");
      }
    }

    if (persist && table.id) {
      try {
        localStorage.setItem("codestats-sort:" + table.id, JSON.stringify({ col: colIdx, dir: dir }));
      } catch (e) {}
    }
  }

  function handleSortHeader(th) {
    var table = th.closest("table[data-sort]");
    if (!table) return;
    var row = th.parentElement;
    if (!row) return;
    var colIdx = Array.prototype.indexOf.call(row.children, th);
    if (colIdx < 0) return;
    var curDir = th.getAttribute("data-dir");
    var nextDir = curDir === "asc" ? "desc" : "asc";
    sortTable(table, colIdx, nextDir, true);
  }

  function restoreTableSorts() {
    var tables = document.querySelectorAll("table[data-sort][id]");
    for (var i = 0; i < tables.length; i++) {
      var tbl = tables[i];
      if (!tbl.id) continue;
      try {
        var raw = localStorage.getItem("codestats-sort:" + tbl.id);
        if (!raw) continue;
        var saved = JSON.parse(raw);
        if (saved && typeof saved.col === "number" && (saved.dir === "asc" || saved.dir === "desc")) {
          var ths = tbl.querySelectorAll("thead th");
          if (saved.col >= 0 && saved.col < ths.length) {
            sortTable(tbl, saved.col, saved.dir, false);
          }
        }
      } catch (e) {}
    }
  }

  /* ---- Status polling & fast-scan rescan (CONTRACTS 14, R9) ---- */

  var reloading = false;
  var statusState = {
    el: null,
    target: null,
    timer: null,
    sawBusy: false,
    lastScannedTs: null,
    allMaxTs: 0,
    rescanTimer: null
  };

  function reloadOnce() {
    if (reloading) return;
    reloading = true;
    location.reload();
  }

  function maxTsFromAll(data) {
    if (!data || !data.jobs) return 0;
    var mx = 0;
    Object.keys(data.jobs).forEach(function (k) {
      var j = data.jobs[k];
      if (j && typeof j.scanned_ts === "number" && j.scanned_ts > mx) {
        mx = j.scanned_ts;
      }
    });
    return mx;
  }

  function renderStatusText(el, target, data) {
    if (!el || !data) return;
    if (target === "all") {
      if (data.active > 0) {
        var total = data.jobs ? Object.keys(data.jobs).length : 0;
        var cur = data.current ? (" \u00b7 " + data.current) : "";
        var q = data.queued > 0 ? (" (" + data.queued + " queued)") : "";
        el.textContent = "Scanning" + cur + q + (total && !q ? " \u00b7 " + data.active + " active" : "");
      } else {
        el.textContent = "";
      }
      return;
    }
    var st = data.state || "idle";
    if (st === "scanning") {
      el.textContent = data.step ? ("Scanning \u00b7 " + data.step) : "Scanning\u2026";
    } else if (st === "queued") {
      el.textContent = "Queued for scan\u2026";
    } else if (st === "error") {
      el.textContent = data.error ? ("Scan failed: " + data.error) : "Scan failed";
    } else {
      el.textContent = "";
    }
  }

  async function pollPassiveStatus() {
    var el = statusState.el;
    var target = statusState.target;
    if (!el || !target || reloading) return;
    var url = target === "all" ? "/api/status" : ("/api/status?id=" + encodeURIComponent(target));
    var data = await get(url);
    if (!data || reloading) return;

    renderStatusText(el, target, data);

    if (target === "all") {
      statusState.allMaxTs = maxTsFromAll(data);
      var busyAll = (data.active || 0) > 0 || (data.queued || 0) > 0;
      if (busyAll) {
        statusState.sawBusy = true;
        statusState.timer = setTimeout(pollPassiveStatus, 2000);
      } else if (statusState.sawBusy) {
        reloadOnce();
      }
    } else {
      if (typeof data.scanned_ts === "number") {
        statusState.lastScannedTs = data.scanned_ts;
      }
      var st = data.state || "idle";
      if (st === "queued" || st === "scanning") {
        statusState.sawBusy = true;
        statusState.timer = setTimeout(pollPassiveStatus, 2000);
      } else if (st === "idle" && statusState.sawBusy) {
        reloadOnce();
      }
    }
  }

  function initStatusWatcher() {
    var el = document.querySelector("[data-status]");
    if (!el) return;
    statusState.el = el;
    statusState.target = el.getAttribute("data-status") || "";
    var attrTs = el.getAttribute("data-scanned-ts");
    if (attrTs !== null && attrTs !== "") {
      var parsed = parseFloat(attrTs);
      if (Number.isFinite(parsed)) statusState.lastScannedTs = parsed;
    }
    if (statusState.target) {
      pollPassiveStatus();
    }
  }

  async function triggerRescan(btn) {
    var target = btn.getAttribute("data-rescan") || btn.getAttribute("data-id") || "";
    if (!target) return;

    // Remember current scanned_ts BEFORE posting /api/rescan (R9).
    var baselineTs = 0;
    if (target === "all") {
      if (statusState.target === "all" && statusState.allMaxTs > 0) {
        baselineTs = statusState.allMaxTs;
      } else {
        var preAll = await get("/api/status");
        baselineTs = maxTsFromAll(preAll);
      }
    } else {
      if (statusState.target === target && typeof statusState.lastScannedTs === "number") {
        baselineTs = statusState.lastScannedTs;
      } else if (
        statusState.el &&
        statusState.el.getAttribute("data-status") === target &&
        statusState.el.getAttribute("data-scanned-ts")
      ) {
        baselineTs = parseFloat(statusState.el.getAttribute("data-scanned-ts")) || 0;
      } else {
        var preOne = await get("/api/status?id=" + encodeURIComponent(target));
        baselineTs = (preOne && typeof preOne.scanned_ts === "number") ? preOne.scanned_ts : 0;
      }
    }

    var res = await post("/api/rescan", { id: target });
    if (!res.ok) {
      toast(res.error || "Could not start scan.", "err");
      return;
    }
    toast(target === "all" ? "Rescanning all codebases\u2026" : "Scan queued\u2026", "ok");

    if (statusState.timer) {
      clearTimeout(statusState.timer);
      statusState.timer = null;
    }
    if (statusState.rescanTimer) {
      clearTimeout(statusState.rescanTimer);
      statusState.rescanTimer = null;
    }

    var sawBusy = false;
    var polls = 0;
    var url = target === "all" ? "/api/status" : ("/api/status?id=" + encodeURIComponent(target));

    async function pollRescan() {
      if (reloading) return;
      polls += 1;
      var data = await get(url);
      if (reloading) return;

      if (data) {
        if (statusState.el && statusState.target === target) {
          renderStatusText(statusState.el, target, data);
        }
        if (target === "all") {
          var busy = (data.active || 0) > 0 || (data.queued || 0) > 0;
          var curMax = maxTsFromAll(data);
          if (busy) {
            sawBusy = true;
          } else if (sawBusy || (curMax > baselineTs)) {
            reloadOnce();
            return;
          }
        } else {
          var st = data.state || "idle";
          if (st === "error") {
            toast(data.error || "Scan failed.", "err");
            return;
          }
          if (st === "queued" || st === "scanning") {
            sawBusy = true;
          } else if (st === "idle") {
            var newer = typeof data.scanned_ts === "number" && data.scanned_ts > baselineTs;
            if (newer || sawBusy) {
              reloadOnce();
              return;
            }
          }
        }
      }

      if (polls < 600) {
        statusState.rescanTimer = setTimeout(pollRescan, 1000);
      }
    }

    pollRescan();
  }

  /* ---- Single document click handler reading data-* at click time (R26) ---- */

  document.addEventListener("click", async function (e) {
    var target = e.target;
    if (!target || !target.closest) return;

    var themeBtn = target.closest("[data-theme-toggle]");
    if (themeBtn) {
      e.preventDefault();
      toggleTheme();
      return;
    }

    var gradeHelpOpen = target.closest("[data-grade-help]");
    if (gradeHelpOpen) {
      e.preventDefault();
      var gm = document.getElementById("grade-help");
      if (gm) gm.hidden = false;
      return;
    }

    var gradeHelpClose = target.closest("[data-grade-help-close]");
    if (gradeHelpClose || target.id === "grade-help") {
      var gmClose = document.getElementById("grade-help");
      if (gmClose && !gmClose.hidden) {
        e.preventDefault();
        gmClose.hidden = true;
        return;
      }
    }

    var th = target.closest("table[data-sort] thead th");
    if (th) {
      handleSortHeader(th);
      return;
    }

    var rescanBtn = target.closest("[data-rescan]");
    if (rescanBtn) {
      e.preventDefault();
      await triggerRescan(rescanBtn);
      return;
    }

    var forgetBtn = target.closest("[data-forget]");
    if (forgetBtn) {
      e.preventDefault();
      var fid = forgetBtn.getAttribute("data-forget") || forgetBtn.getAttribute("data-id") || "";
      if (!fid) return;
      if (!window.confirm("Remove this codebase from your list? Saved history files on disk are kept.")) {
        return;
      }
      var fres = await post("/api/forget", { id: fid });
      if (fres.ok) {
        if (location.pathname.indexOf("/c/" + fid) === 0) {
          location.href = "/";
        } else {
          location.reload();
        }
      } else {
        toast(fres.error || "Could not remove codebase.", "err");
      }
      return;
    }

    var openBtn = target.closest("[data-open]");
    if (openBtn) {
      e.preventDefault();
      if (openBtn.disabled || openBtn.getAttribute("aria-disabled") === "true") return;
      var kind = openBtn.getAttribute("data-open") || "";
      var oid = openBtn.getAttribute("data-id") || "";
      var opath = openBtn.getAttribute("data-path") || "";
      var ores = await post("/api/open", { id: oid, kind: kind, path: opath });
      if (ores.ok) {
        toast("Opened.", "ok");
      } else {
        toast(ores.error || "Could not open target.", "err");
      }
      return;
    }

    var briefBtn = target.closest("[data-brief]");
    if (briefBtn) {
      e.preventDefault();
      var bkind = briefBtn.getAttribute("data-brief") || "about";
      var bid = briefBtn.getAttribute("data-id") || "";
      briefBtn.disabled = true;
      var bres = await post("/api/brief", { id: bid, kind: bkind });
      briefBtn.disabled = false;
      if (bres.ok) {
        toast(bres.message || "Writing briefing in the background\u2026", "ok");
        if (briefBtn.hasAttribute("data-reload")) location.reload();
      } else {
        toast(bres.error || "Could not start briefing.", "err");
      }
      return;
    }

    var postBtn = target.closest("[data-post]");
    if (postBtn && postBtn.tagName !== "FORM") {
      e.preventDefault();
      var confirmMsg = postBtn.getAttribute("data-confirm");
      if (confirmMsg && !window.confirm(confirmMsg)) return;
      var purl = postBtn.getAttribute("data-post");
      var fields = {};
      for (var i = 0; i < postBtn.attributes.length; i++) {
        var attr = postBtn.attributes[i];
        if (attr.name.indexOf("data-field-") === 0) {
          fields[attr.name.slice("data-field-".length)] = attr.value;
        }
      }
      var pres = await post(purl, fields);
      if (pres.ok) {
        toast(pres.message || "Done.", "ok");
        if (postBtn.hasAttribute("data-reload")) location.reload();
      } else {
        toast(pres.error || "Action failed.", "err");
      }
    }
  });

  /* ---- Keyboard sort for accessible headers ---- */

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      var gm = document.getElementById("grade-help");
      if (gm && !gm.hidden) {
        e.preventDefault();
        gm.hidden = true;
        return;
      }
    }
    if (e.key !== "Enter" && e.key !== " ") return;
    var th = e.target && e.target.closest ? e.target.closest("table[data-sort] thead th") : null;
    if (!th) return;
    e.preventDefault();
    handleSortHeader(th);
  });

  /* ---- Form POST handler: <form data-post="/api/..." [data-reload]> (R10) ---- */

  document.addEventListener("submit", async function (e) {
    var form = e.target && e.target.closest ? e.target.closest("form[data-post]") : null;
    if (!form) return;
    e.preventDefault();
    var url = form.getAttribute("data-post");
    var fd = new FormData(form);
    var res = await post(url, fd);
    if (res.ok) {
      toast(res.message || "Saved.", "ok");
      if (form.hasAttribute("data-reload")) {
        location.reload();
      }
    } else {
      toast(res.error || "Could not save.", "err");
    }
  });

  /* ---- Filter inputs: comma-separated selectors in data-filter (CONTRACTS 14, R10) ---- */

  document.addEventListener("input", function (e) {
    var inp = e.target && e.target.closest ? e.target.closest("input[data-filter]") : null;
    if (!inp) return;
    var sel = inp.getAttribute("data-filter") || "";
    if (!sel) return;
    var q = inp.value.trim().toLowerCase();
    var targets;
    try {
      targets = document.querySelectorAll(sel);
    } catch (err) {
      return;
    }
    for (var i = 0; i < targets.length; i++) {
      var box = targets[i];
      var rows = box.matches("table")
        ? box.querySelectorAll("tbody tr:not([data-pad]):not(.tbl-empty)")
        : box.querySelectorAll("[data-row], tbody tr:not([data-pad]):not(.tbl-empty)");
      for (var j = 0; j < rows.length; j++) {
        var row = rows[j];
        row.hidden = q !== "" && row.textContent.toLowerCase().indexOf(q) === -1;
      }
    }
  });

  /* ---- Mobile codebase <select> navigation (P 1.8, R26) ---- */

  document.addEventListener("change", function (e) {
    var sel = e.target && e.target.closest ? e.target.closest("select[data-mobile-nav]") : null;
    if (!sel) return;
    var dest = sel.value;
    if (dest && dest !== location.pathname) {
      location.href = dest;
    }
  });

  /* ---- Init ---- */

  restoreTableSorts();
  initStatusWatcher();
})();
