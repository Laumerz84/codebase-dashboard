/* Interactive codebase treemap (PAGES 5, CONTRACTS 11, R26, R41, R52). */
(function () {
  "use strict";

  var rootEl = document.getElementById("map-root");
  if (!rootEl) return;

  var cid = rootEl.getAttribute("data-cid") || "";
  var cbName = rootEl.getAttribute("data-name") || cid;
  var isScanned = rootEl.getAttribute("data-scanned") === "1";
  var canvas = document.getElementById("map-canvas");
  var stageEl = document.getElementById("map-stage");
  var emptyEl = document.getElementById("map-empty");
  var legendEl = document.getElementById("map-legend");
  var crumbsEl = document.getElementById("map-crumbs");
  var hoverBarEl = document.getElementById("map-hover");

  var detKindEl = document.getElementById("map-det-kind");
  var detBadgeEl = document.getElementById("map-det-badge");
  var detPathEl = document.getElementById("map-det-path");
  var detLinesEl = document.getElementById("map-d-lines");
  var detChangesEl = document.getElementById("map-d-changes");
  var detLastEl = document.getElementById("map-d-last");
  var detTangleEl = document.getElementById("map-d-tangle");
  var detWhoEl = document.getElementById("map-d-who");
  var detLangEl = document.getElementById("map-d-lang");
  var detFlagsEl = document.getElementById("map-d-flags");
  var detPageBtn = document.getElementById("map-det-page");
  var detOpenWrap = document.getElementById("map-det-open");

  if (!isScanned || !canvas || !window.Treemap) return;

  var state = {
    mode: "heat",
    zoomDir: "",
    selectedId: null,
    hoverId: null,
    scannedTs: null,
    files: [],
    fileById: Object.create(null),
    folderById: Object.create(null),
    rootFolder: null,
    rects: [],
    maxChanges: 0,
    aiSet: Object.create(null),
    humanOrder: [],
    langOrder: [],
    hasGithub: false
  };

  if (detOpenWrap) {
    var ghBtn = detOpenWrap.querySelector('[data-open="github"]');
    state.hasGithub = Boolean(ghBtn && !ghBtn.disabled && ghBtn.getAttribute("aria-disabled") !== "true");
  }

  function escHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function midEllipsis(path, maxLen) {
    var s = String(path || "");
    if (s.length <= maxLen) return s;
    var head = Math.max(6, Math.floor((maxLen - 1) * 0.4));
    var tail = Math.max(6, maxLen - 1 - head);
    return s.slice(0, head) + "\u2026" + s.slice(-tail);
  }

  function fmtInt(n) {
    if (n === null || n === undefined || !Number.isFinite(Number(n))) return "\u2013";
    return Number(n).toLocaleString();
  }

  function relTime(ts) {
    if (ts === null || ts === undefined) return "\u2013";
    var t = Number(ts);
    if (!Number.isFinite(t) || t <= 0) return "\u2013";
    var diff = Math.max(0, Date.now() / 1000 - t);
    if (diff < 60) return "just now";
    if (diff < 3600) {
      var m = Math.floor(diff / 60);
      return m === 1 ? "1 min ago" : m + " mins ago";
    }
    if (diff < 86400) {
      var h = Math.floor(diff / 3600);
      return h === 1 ? "1 hour ago" : h + " hours ago";
    }
    if (diff < 86400 * 30) {
      var d = Math.floor(diff / 86400);
      return d === 1 ? "1 day ago" : d + " days ago";
    }
    if (diff < 86400 * 365) {
      var mo = Math.floor(diff / (86400 * 30));
      return mo === 1 ? "1 month ago" : mo + " months ago";
    }
    var yr = Math.floor(diff / (86400 * 365));
    return yr === 1 ? "1 year ago" : yr + " years ago";
  }

  function readColors() {
    var cs = getComputedStyle(document.documentElement);
    function tok(name, fb) {
      var v = cs.getPropertyValue(name);
      return v ? v.trim() : fb;
    }
    return {
      card: tok("--card", "#ffffff"),
      soft: tok("--soft", "#f1f4f9"),
      muted: tok("--muted", "#6b7280"),
      accent: tok("--accent", "#3366ff"),
      green: tok("--green", "#16a34a"),
      greenBg: tok("--green-bg", "#e7f6ec"),
      amber: tok("--amber", "#b45309"),
      amberBg: tok("--amber-bg", "#fef3c7"),
      red: tok("--red", "#dc2626"),
      redBg: tok("--red-bg", "#fdecec"),
      heat: [
        tok("--heat-0", "#ebedf0"),
        tok("--heat-1", "#c7d9ff"),
        tok("--heat-2", "#8cb2ff"),
        tok("--heat-3", "#4f81ff"),
        tok("--heat-4", "#2451d6")
      ],
      lang: [
        tok("--lang-0", "#3366ff"),
        tok("--lang-1", "#10b981"),
        tok("--lang-2", "#f59e0b"),
        tok("--lang-3", "#8b5cf6"),
        tok("--lang-4", "#ef4444"),
        tok("--lang-5", "#06b6d4")
      ]
    };
  }

  function buildTree(rawFiles, rawPeople) {
    state.files = [];
    state.fileById = Object.create(null);
    state.folderById = Object.create(null);
    state.maxChanges = 0;
    state.aiSet = Object.create(null);
    state.humanOrder = [];
    state.langOrder = [];

    if (Array.isArray(rawPeople)) {
      for (var p = 0; p < rawPeople.length; p++) {
        var entry = rawPeople[p];
        if (!Array.isArray(entry) || !entry[0]) continue;
        var pname = String(entry[0]);
        if (entry[1]) {
          state.aiSet[pname] = true;
        } else {
          state.humanOrder.push(pname);
        }
      }
    }

    var langLines = Object.create(null);
    var root = makeFolder("", cbName);
    state.folderById[""] = root;

    for (var i = 0; i < rawFiles.length; i++) {
      var r = rawFiles[i];
      if (!Array.isArray(r) || r.length < 10 || typeof r[0] !== "string") continue;
      var path = r[0].replace(/\\/g, "/");
      var f = {
        id: path,
        name: path.indexOf("/") >= 0 ? path.slice(path.lastIndexOf("/") + 1) : path,
        language: String(r[1] || ""),
        lines: Number(r[2]) || 0,
        changes: Number(r[3]) || 0,
        lastTs: r[4] == null ? null : Number(r[4]),
        maxScore: Number(r[5]) || 0,
        who: String(r[6] || ""),
        dirty: Number(r[7]) ? 1 : 0,
        todos: Number(r[8]) || 0,
        dupLines: Number(r[9]) || 0,
        topFn: r.length > 10 && r[10] ? String(r[10]) : ""
      };
      state.files.push(f);
      state.fileById[f.id] = f;
      if (f.changes > state.maxChanges) state.maxChanges = f.changes;
      if (f.language) {
        langLines[f.language] = (langLines[f.language] || 0) + f.lines;
      }

      var parts = path.split("/");
      var cur = root;
      var curPath = "";
      for (var seg = 0; seg < parts.length - 1; seg++) {
        curPath = curPath ? (curPath + "/" + parts[seg]) : parts[seg];
        var next = state.folderById[curPath];
        if (!next) {
          next = makeFolder(curPath, parts[seg]);
          state.folderById[curPath] = next;
          cur.subfolders.push(next);
        }
        cur = next;
      }
      cur.files.push(f);
    }

    state.langOrder = Object.keys(langLines).sort(function (a, b) {
      if (langLines[b] !== langLines[a]) return langLines[b] - langLines[a];
      return a < b ? -1 : a > b ? 1 : 0;
    });

    aggregateFolder(root);
    state.rootFolder = root;
  }

  function makeFolder(id, name) {
    return {
      id: id,
      name: name,
      subfolders: [],
      files: [],
      fileCount: 0,
      lines: 0,
      changes: 0,
      lastTs: null,
      maxScore: 0,
      topFn: "",
      who: "",
      dirtyCount: 0,
      todos: 0,
      dupLines: 0,
      whoCounts: Object.create(null)
    };
  }

  function aggregateFolder(folder) {
    var whoCounts = Object.create(null);
    var fileCount = 0;
    var lines = 0;
    var changes = 0;
    var lastTs = null;
    var maxScore = 0;
    var topFn = "";
    var dirtyCount = 0;
    var todos = 0;
    var dupLines = 0;

    for (var i = 0; i < folder.subfolders.length; i++) {
      var sub = folder.subfolders[i];
      aggregateFolder(sub);
      fileCount += sub.fileCount;
      lines += sub.lines;
      changes += sub.changes;
      dirtyCount += sub.dirtyCount;
      todos += sub.todos;
      dupLines += sub.dupLines;
      if (sub.lastTs !== null && (lastTs === null || sub.lastTs > lastTs)) {
        lastTs = sub.lastTs;
      }
      if (sub.maxScore > maxScore || (sub.maxScore === maxScore && !topFn && sub.topFn)) {
        maxScore = sub.maxScore;
        topFn = sub.topFn;
      }
      var sk = Object.keys(sub.whoCounts);
      for (var s = 0; s < sk.length; s++) {
        whoCounts[sk[s]] = (whoCounts[sk[s]] || 0) + sub.whoCounts[sk[s]];
      }
    }

    for (var j = 0; j < folder.files.length; j++) {
      var f = folder.files[j];
      fileCount += 1;
      lines += f.lines;
      changes += f.changes;
      dirtyCount += f.dirty;
      todos += f.todos;
      dupLines += f.dupLines;
      if (f.lastTs !== null && (lastTs === null || f.lastTs > lastTs)) {
        lastTs = f.lastTs;
      }
      if (f.maxScore > maxScore || (f.maxScore === maxScore && !topFn && f.topFn)) {
        maxScore = f.maxScore;
        topFn = f.topFn;
      }
      if (f.who) {
        whoCounts[f.who] = (whoCounts[f.who] || 0) + 1;
      }
    }

    var topWho = "";
    var topWhoN = 0;
    var wk = Object.keys(whoCounts).sort();
    for (var w = 0; w < wk.length; w++) {
      if (whoCounts[wk[w]] > topWhoN) {
        topWhoN = whoCounts[wk[w]];
        topWho = wk[w];
      }
    }

    folder.fileCount = fileCount;
    folder.lines = lines;
    folder.changes = changes;
    folder.lastTs = lastTs;
    folder.maxScore = maxScore;
    folder.topFn = topFn;
    folder.who = topWho;
    folder.dirtyCount = dirtyCount;
    folder.todos = todos;
    folder.dupLines = dupLines;
    folder.whoCounts = whoCounts;
  }

  function toTreemapItems(folder) {
    var items = [];
    for (var i = 0; i < folder.subfolders.length; i++) {
      var sub = folder.subfolders[i];
      var children = toTreemapItems(sub);
      if (children.length) {
        items.push({ id: sub.id, value: Math.max(1, sub.lines), children: children });
      }
    }
    for (var j = 0; j < folder.files.length; j++) {
      var f = folder.files[j];
      items.push({ id: f.id, value: Math.max(1, f.lines) });
    }
    return items;
  }

  function colourForFile(f, c) {
    var mode = state.mode;
    if (mode === "heat") {
      if (f.changes <= 0 || state.maxChanges <= 0) return c.heat[0];
      var bucket = Math.min(4, Math.max(1, Math.ceil((f.changes / state.maxChanges) * 4)));
      return c.heat[bucket];
    }
    if (mode === "age") {
      if (f.lastTs === null || f.lastTs <= 0) return c.heat[0];
      var ref = state.scannedTs || (Date.now() / 1000);
      var days = Math.max(0, (ref - f.lastTs) / 86400);
      if (days <= 7) return c.heat[4];
      if (days <= 30) return c.heat[3];
      if (days <= 90) return c.heat[2];
      if (days <= 365) return c.heat[1];
      return c.heat[0];
    }
    if (mode === "tangle") {
      if (f.maxScore <= 0) return c.heat[0];
      if (f.maxScore <= 5) return c.green;
      if (f.maxScore <= 10) return c.amber;
      return c.red;
    }
    if (mode === "who") {
      if (!f.who) return c.heat[0];
      if (state.aiSet[f.who]) return c.lang[3];
      var humanPalette = [c.lang[0], c.lang[1], c.lang[2], c.lang[5], c.lang[4]];
      var hi = state.humanOrder.indexOf(f.who);
      if (hi >= 0 && hi < humanPalette.length) return humanPalette[hi];
      return c.muted;
    }
    if (mode === "language") {
      if (!f.language) return c.heat[0];
      var li = state.langOrder.indexOf(f.language);
      if (li >= 0 && li < c.lang.length) return c.lang[li];
      return c.muted;
    }
    if (mode === "duplicates") {
      if (f.dupLines <= 0) return c.heat[0];
      var ratio = f.dupLines / Math.max(1, f.lines);
      if (ratio < 0.1) return c.heat[1];
      if (ratio < 0.3) return c.amber;
      return c.red;
    }
    if (mode === "todos") {
      if (f.todos <= 0) return c.heat[0];
      if (f.todos === 1) return c.heat[1];
      if (f.todos <= 3) return c.heat[2];
      if (f.todos <= 7) return c.heat[3];
      return c.heat[4];
    }
    if (mode === "dirty") {
      return f.dirty ? c.amber : c.heat[0];
    }
    return c.heat[0];
  }

  function swatch(color, label) {
    return (
      '<span class="map-lg-item">' +
      '<i class="map-lg-sw" style="background:' + escHtml(color) + '"></i>' +
      '<span>' + escHtml(label) + '</span>' +
      '</span>'
    );
  }

  function renderLegend() {
    if (!legendEl) return;
    var c = readColors();
    var mode = state.mode;
    var parts = [];

    if (mode === "heat") {
      parts.push('<span class="map-lg-lbl muted">Changes in 90 days:</span>');
      parts.push(swatch(c.heat[0], "0"));
      parts.push(swatch(c.heat[1], "Low"));
      parts.push(swatch(c.heat[2], "Moderate"));
      parts.push(swatch(c.heat[3], "Busy"));
      parts.push(swatch(c.heat[4], state.maxChanges > 0 ? ("High (" + state.maxChanges + ")") : "High"));
    } else if (mode === "age") {
      parts.push('<span class="map-lg-lbl muted">Time since last change:</span>');
      parts.push(swatch(c.heat[4], "\u2264 7d"));
      parts.push(swatch(c.heat[3], "\u2264 30d"));
      parts.push(swatch(c.heat[2], "\u2264 90d"));
      parts.push(swatch(c.heat[1], "\u2264 1y"));
      parts.push(swatch(c.heat[0], "> 1y / none"));
    } else if (mode === "tangle") {
      parts.push('<span class="map-lg-lbl muted">Highest tangle score:</span>');
      parts.push(swatch(c.heat[0], "None (0)"));
      parts.push(swatch(c.green, "Low (1\u20135)"));
      parts.push(swatch(c.amber, "Medium (6\u201310)"));
      parts.push(swatch(c.red, "High (> 10)"));
    } else if (mode === "who") {
      parts.push('<span class="map-lg-lbl muted">Most frequent contributor:</span>');
      var hasAi = Object.keys(state.aiSet).length > 0;
      if (hasAi) parts.push(swatch(c.lang[3], "AI helpers"));
      var humanPalette = [c.lang[0], c.lang[1], c.lang[2], c.lang[5], c.lang[4]];
      for (var h = 0; h < Math.min(5, state.humanOrder.length); h++) {
        parts.push(swatch(humanPalette[h], state.humanOrder[h]));
      }
      if (state.humanOrder.length > 5) parts.push(swatch(c.muted, "Other"));
      parts.push(swatch(c.heat[0], "None"));
    } else if (mode === "language") {
      parts.push('<span class="map-lg-lbl muted">Language:</span>');
      for (var l = 0; l < Math.min(6, state.langOrder.length); l++) {
        parts.push(swatch(c.lang[l], state.langOrder[l]));
      }
      if (state.langOrder.length > 6) parts.push(swatch(c.muted, "Other"));
    } else if (mode === "duplicates") {
      parts.push('<span class="map-lg-lbl muted">Repeated lines:</span>');
      parts.push(swatch(c.heat[0], "None"));
      parts.push(swatch(c.heat[1], "< 10%"));
      parts.push(swatch(c.amber, "10\u201330%"));
      parts.push(swatch(c.red, "> 30%"));
    } else if (mode === "todos") {
      parts.push('<span class="map-lg-lbl muted">TODO / FIXME count:</span>');
      parts.push(swatch(c.heat[0], "0"));
      parts.push(swatch(c.heat[1], "1"));
      parts.push(swatch(c.heat[2], "2\u20133"));
      parts.push(swatch(c.heat[3], "4\u20137"));
      parts.push(swatch(c.heat[4], "8+"));
    } else if (mode === "dirty") {
      parts.push('<span class="map-lg-lbl muted">Working tree:</span>');
      parts.push(swatch(c.amber, "Not committed"));
      parts.push(swatch(c.heat[0], "Clean"));
    }

    legendEl.innerHTML = parts.join("");
  }

  function renderCrumbs() {
    if (!crumbsEl) return;
    var parts = [];
    if (!state.zoomDir) {
      parts.push('<span class="map-crumb-cur">' + escHtml(cbName) + '</span>');
      parts.push('<span class="map-crumb-hint muted">Click a folder label to zoom in \u00b7 click a file to inspect</span>');
    } else {
      var segs = state.zoomDir.split("/");
      var parentDir = segs.length > 1 ? segs.slice(0, -1).join("/") : "";
      parts.push(
        '<button type="button" class="chip sm map-up-btn" data-map-zoom="' + escHtml(parentDir) + '">\u2190 Back up</button>'
      );
      parts.push(
        '<button type="button" class="map-crumb-link" data-map-zoom="">' + escHtml(cbName) + '</button>'
      );
      var acc = "";
      for (var i = 0; i < segs.length; i++) {
        acc = acc ? (acc + "/" + segs[i]) : segs[i];
        parts.push('<span class="map-crumb-sep muted">/</span>');
        if (i === segs.length - 1) {
          parts.push('<span class="map-crumb-cur">' + escHtml(segs[i]) + '</span>');
        } else {
          parts.push(
            '<button type="button" class="map-crumb-link" data-map-zoom="' + escHtml(acc) + '">' +
            escHtml(segs[i]) + '</button>'
          );
        }
      }
    }
    crumbsEl.innerHTML = parts.join("");
  }

  function updateOpenButtons(filePath) {
    if (!detOpenWrap) return;
    var btns = detOpenWrap.querySelectorAll("[data-open]");
    for (var i = 0; i < btns.length; i++) {
      var b = btns[i];
      var curKind = b.getAttribute("data-open");
      if (curKind === "folder" || curKind === "reveal") {
        if (filePath) {
          b.setAttribute("data-open", "reveal");
          b.setAttribute("data-path", filePath);
          b.setAttribute("title", "Reveal file in Explorer");
          var sp1 = b.querySelector("span");
          if (sp1) sp1.textContent = "Reveal";
        } else {
          b.setAttribute("data-open", "folder");
          b.setAttribute("data-path", "");
          b.setAttribute("title", "Open folder in Explorer");
          var sp2 = b.querySelector("span");
          if (sp2) sp2.textContent = "Folder";
        }
      } else {
        b.setAttribute("data-path", filePath || "");
        if (curKind === "github") {
          b.disabled = !state.hasGithub;
          if (!state.hasGithub) {
            b.setAttribute("aria-disabled", "true");
          } else {
            b.removeAttribute("aria-disabled");
          }
        }
      }
    }
  }

  function renderWhoCell(who) {
    if (!detWhoEl) return;
    if (!who) {
      detWhoEl.textContent = "\u2013";
      return;
    }
    var isAi = Boolean(state.aiSet[who]);
    detWhoEl.innerHTML =
      '<span class="who' + (isAi ? " who-ai" : "") + '" title="' + escHtml(who) + '">' +
      '<span>' + escHtml(who) + '</span></span>';
  }

  function renderDetail() {
    var selFile = state.selectedId ? state.fileById[state.selectedId] : null;
    if (selFile) {
      if (detKindEl) detKindEl.textContent = "Selected file";
      if (detBadgeEl) detBadgeEl.textContent = selFile.language || "File";
      if (detPathEl) {
        detPathEl.textContent = midEllipsis(selFile.id, 38);
        detPathEl.title = selFile.id;
      }
      if (detLinesEl) detLinesEl.textContent = fmtInt(selFile.lines);
      if (detChangesEl) detChangesEl.textContent = fmtInt(selFile.changes);
      if (detLastEl) detLastEl.textContent = relTime(selFile.lastTs);
      if (detTangleEl) {
        if (selFile.topFn && selFile.maxScore > 0) {
          detTangleEl.textContent = selFile.topFn + " (" + selFile.maxScore + ")";
          detTangleEl.title = selFile.topFn + " \u00b7 score " + selFile.maxScore;
        } else if (selFile.maxScore > 0) {
          detTangleEl.textContent = String(selFile.maxScore);
          detTangleEl.title = "Highest tangle score " + selFile.maxScore;
        } else {
          detTangleEl.textContent = "\u2013";
          detTangleEl.title = "";
        }
      }
      renderWhoCell(selFile.who);
      if (detLangEl) detLangEl.textContent = selFile.language || "\u2013";
      if (detFlagsEl) {
        var flags = [];
        if (selFile.dirty) flags.push("Uncommitted");
        if (selFile.todos > 0) flags.push(selFile.todos + " TODOs");
        if (selFile.dupLines > 0) flags.push(selFile.dupLines + " dup lines");
        detFlagsEl.textContent = flags.length ? flags.join(" \u00b7 ") : "Clean";
      }
      if (detPageBtn) {
        detPageBtn.textContent = "Open file page";
        detPageBtn.href = "/c/" + encodeURIComponent(cid) + "/file?path=" + encodeURIComponent(selFile.id);
      }
      updateOpenButtons(selFile.id);
      return;
    }

    var folder = state.folderById[state.zoomDir] || state.rootFolder;
    if (!folder) return;
    var isRoot = folder.id === "";
    if (detKindEl) detKindEl.textContent = isRoot ? "Codebase totals" : "Folder totals";
    if (detBadgeEl) detBadgeEl.textContent = fmtInt(folder.fileCount) + (folder.fileCount === 1 ? " file" : " files");
    if (detPathEl) {
      var displayPath = isRoot ? cbName : folder.id + "/";
      detPathEl.textContent = midEllipsis(displayPath, 38);
      detPathEl.title = displayPath;
    }
    if (detLinesEl) detLinesEl.textContent = fmtInt(folder.lines);
    if (detChangesEl) detChangesEl.textContent = fmtInt(folder.changes);
    if (detLastEl) detLastEl.textContent = relTime(folder.lastTs);
    if (detTangleEl) {
      if (folder.topFn && folder.maxScore > 0) {
        detTangleEl.textContent = folder.topFn + " (" + folder.maxScore + ")";
        detTangleEl.title = folder.topFn + " \u00b7 score " + folder.maxScore;
      } else if (folder.maxScore > 0) {
        detTangleEl.textContent = String(folder.maxScore);
        detTangleEl.title = "Highest tangle score " + folder.maxScore;
      } else {
        detTangleEl.textContent = "\u2013";
        detTangleEl.title = "";
      }
    }
    renderWhoCell(folder.who);
    if (detLangEl) detLangEl.textContent = fmtInt(folder.fileCount) + " code files";
    if (detFlagsEl) {
      var fFlags = [];
      if (folder.dirtyCount > 0) fFlags.push(folder.dirtyCount + " uncommitted");
      if (folder.todos > 0) fFlags.push(folder.todos + " TODOs");
      if (folder.dupLines > 0) fFlags.push(folder.dupLines + " dup lines");
      detFlagsEl.textContent = fFlags.length ? fFlags.join(" \u00b7 ") : "Clean";
    }
    if (detPageBtn) {
      if (isRoot) {
        detPageBtn.textContent = "Open folders";
        detPageBtn.href = "/c/" + encodeURIComponent(cid) + "/folders";
      } else {
        detPageBtn.textContent = "Open folder page";
        detPageBtn.href = "/c/" + encodeURIComponent(cid) + "/folders?dir=" + encodeURIComponent(folder.id);
      }
    }
    updateOpenButtons("");
  }

  function renderHoverBar() {
    if (!hoverBarEl) return;
    if (!state.hoverId) {
      hoverBarEl.textContent = state.files.length
        ? (fmtInt(state.files.length) + " code files \u00b7 click a folder to zoom in, click a file to select")
        : "No code files in the last scan.";
      return;
    }
    var f = state.fileById[state.hoverId];
    if (f) {
      var metric = "";
      if (state.mode === "heat") metric = f.changes + " changes";
      else if (state.mode === "age") metric = relTime(f.lastTs);
      else if (state.mode === "tangle") metric = "tangle " + f.maxScore;
      else if (state.mode === "who") metric = f.who || "unknown";
      else if (state.mode === "language") metric = f.language || "\u2013";
      else if (state.mode === "duplicates") metric = f.dupLines + " dup lines";
      else if (state.mode === "todos") metric = f.todos + " TODOs";
      else if (state.mode === "dirty") metric = f.dirty ? "not committed" : "clean";
      hoverBarEl.textContent = f.id + " \u00b7 " + fmtInt(f.lines) + " lines \u00b7 " + metric;
      return;
    }
    var dir = state.folderById[state.hoverId];
    if (dir) {
      hoverBarEl.textContent =
        dir.id + "/ \u00b7 " + fmtInt(dir.fileCount) + " files \u00b7 " + fmtInt(dir.lines) + " lines (click to zoom in)";
    }
  }

  function recomputeAndDraw() {
    var folder = state.folderById[state.zoomDir] || state.rootFolder;
    if (!folder || folder.fileCount === 0) {
      state.rects = [];
      if (emptyEl) emptyEl.hidden = false;
      window.Treemap.draw(canvas, [], function () { return null; }, function () { return null; });
      return;
    }
    if (emptyEl) emptyEl.hidden = true;
    var w = stageEl ? stageEl.clientWidth : canvas.clientWidth;
    var h = stageEl ? stageEl.clientHeight : canvas.clientHeight;
    if (w <= 0 || h <= 0) return;

    var items = toTreemapItems(folder);
    state.rects = window.Treemap.layout(items, w, h);
    drawOnly();
  }

  function drawOnly() {
    var c = readColors();
    window.Treemap.draw(
      canvas,
      state.rects,
      function (rect) {
        if (rect.isGroup) return c.card;
        var f = state.fileById[rect.id];
        return f ? colourForFile(f, c) : null;
      },
      function (rect) {
        if (rect.isGroup) {
          var dir = state.folderById[rect.id];
          return dir ? dir.name : rect.id;
        }
        var f = state.fileById[rect.id];
        return f ? f.name : rect.id;
      },
      {
        hoverId: state.hoverId,
        selectedId: state.selectedId
      }
    );
  }

  function setMode(nextMode) {
    state.mode = nextMode;
    var btns = rootEl.querySelectorAll("[data-map-mode]");
    for (var i = 0; i < btns.length; i++) {
      var on = btns[i].getAttribute("data-map-mode") === nextMode;
      btns[i].classList.toggle("on", on);
      btns[i].setAttribute("aria-pressed", on ? "true" : "false");
    }
    renderLegend();
    renderHoverBar();
    drawOnly();
  }

  function zoomTo(dirId) {
    var target = dirId && state.folderById[dirId] ? dirId : "";
    state.zoomDir = target;
    state.selectedId = null;
    state.hoverId = null;
    renderCrumbs();
    renderDetail();
    renderHoverBar();
    recomputeAndDraw();
  }

  function canvasPoint(e) {
    var rect = canvas.getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  }

  /* ---- Event wiring ---- */

  rootEl.addEventListener("click", function (e) {
    var modeBtn = e.target && e.target.closest ? e.target.closest("[data-map-mode]") : null;
    if (modeBtn) {
      e.preventDefault();
      setMode(modeBtn.getAttribute("data-map-mode") || "heat");
      return;
    }
    var zoomBtn = e.target && e.target.closest ? e.target.closest("[data-map-zoom]") : null;
    if (zoomBtn) {
      e.preventDefault();
      zoomTo(zoomBtn.getAttribute("data-map-zoom") || "");
    }
  });

  canvas.addEventListener("mousemove", function (e) {
    var pt = canvasPoint(e);
    var hit = window.Treemap.hitTest(state.rects, pt.x, pt.y);
    var nextHover = hit ? hit.id : null;
    if (nextHover !== state.hoverId) {
      state.hoverId = nextHover;
      renderHoverBar();
      drawOnly();
    }
  });

  canvas.addEventListener("mouseleave", function () {
    if (state.hoverId !== null) {
      state.hoverId = null;
      renderHoverBar();
      drawOnly();
    }
  });

  canvas.addEventListener("click", function (e) {
    var pt = canvasPoint(e);
    var hit = window.Treemap.hitTest(state.rects, pt.x, pt.y);
    if (!hit) return;
    if (hit.isGroup) {
      zoomTo(hit.id);
    } else {
      state.selectedId = hit.id;
      renderDetail();
      drawOnly();
    }
  });

  canvas.addEventListener("dblclick", function (e) {
    var pt = canvasPoint(e);
    var hit = window.Treemap.hitTest(state.rects, pt.x, pt.y);
    if (!hit) return;
    if (hit.isGroup) {
      zoomTo(hit.id);
    } else {
      var slash = hit.id.lastIndexOf("/");
      if (slash > 0) {
        var parentDir = hit.id.slice(0, slash);
        if (parentDir !== state.zoomDir) {
          zoomTo(parentDir);
        }
      }
    }
  });

  document.addEventListener("codestats:theme", function () {
    renderLegend();
    drawOnly();
  });

  var resizeTimer = null;
  function onResize() {
    if (resizeTimer) clearTimeout(resizeTimer);
    resizeTimer = setTimeout(recomputeAndDraw, 40);
  }
  if (typeof ResizeObserver !== "undefined" && stageEl) {
    new ResizeObserver(onResize).observe(stageEl);
  } else {
    window.addEventListener("resize", onResize);
  }

  /* ---- Initial load ---- */

  (async function init() {
    var data = await window.cs.get("/api/map?id=" + encodeURIComponent(cid));
    if (!data || !Array.isArray(data.files)) {
      if (emptyEl) {
        emptyEl.textContent = "Could not load code map.";
        emptyEl.hidden = false;
      }
      return;
    }
    state.scannedTs = data.scanned_ts == null ? null : Number(data.scanned_ts);
    buildTree(data.files, data.people || []);
    renderLegend();
    renderDetail();
    renderHoverBar();
    recomputeAndDraw();
  })();
})();
