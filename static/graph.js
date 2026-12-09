/* Import graph renderer with default folder/package grouping, bundled edges, and folder expansion.
 *
 * - Groups files into package folders (up to 2 directory levels, e.g. "app/ui", "codestats/pages",
 *   "src", or "(root)") and starts collapsed to package level by default so large codebases stay crisp.
 * - Aggregates all file-to-file imports between visible items into bundled directional curves weighted
 *   by import count; cross-node import loops are highlighted in red while intra-package loops are noted
 *   quietly on the package pill and side inspector.
 * - Clicking a collapsed folder expands it in place (and inspects it in the side panel); clicking an
 *   expanded folder header or "Collapse" folds it back. "Expand all" / "Collapse all" toggles all folders.
 * - Deterministic column layout with automatic column splitting when a group is tall; zero physics, zero CLS.
 */
(function () {
  "use strict";

  var MAX_FILES_PER_EXPANDED = 18;
  var MAX_COLUMN_ROWS = 12;
  var TOP_LIMIT = 10;

  var rootEl = document.getElementById("graph-root");
  if (!rootEl) return;

  var cid = rootEl.getAttribute("data-cid") || "";
  var isScanned = rootEl.getAttribute("data-scanned") === "1";
  var wrapEl = document.getElementById("graph-canvas-wrap");
  var canvas = document.getElementById("graph-canvas");
  var emptyEl = document.getElementById("graph-empty");
  var noteEl = document.getElementById("graph-note");
  var sideEl = document.getElementById("graph-side");
  var toggleAllBtn = document.getElementById("graph-toggle-all");
  if (!wrapEl || !canvas || !sideEl) return;

  var ctx = canvas.getContext("2d");
  if (!ctx) return;

  var state = {
    rawEdges: [],
    cycles: [],
    external: [],
    unresolved: 0,
    totalConnectedFiles: 0,
    totalInternalEdges: 0,
    nodeByPath: Object.create(null),
    importsOf: Object.create(null),
    importedByOf: Object.create(null),
    cycleGroupsOf: Object.create(null),
    cycleNodeSet: Object.create(null),
    packages: [],
    pkgByKey: Object.create(null),
    expanded: Object.create(null),
    visibleItems: [],
    visibleItemMap: Object.create(null),
    bundledEdges: [],
    columns: [],
    hoverId: null,
    selectedKind: null, // "pkg" | "file" | null
    selectedKey: null,
    width: 0,
    height: 0
  };

  function midEllipsis(str, maxLen) {
    var s = String(str || "");
    if (s.length <= maxLen) return s;
    var head = Math.max(4, Math.floor((maxLen - 1) * 0.45));
    var tail = Math.max(4, (maxLen - 1) - head);
    return s.slice(0, head) + "\u2026" + s.slice(s.length - tail);
  }

  function topFolder(path) {
    var idx = path.indexOf("/");
    return idx === -1 ? "" : path.slice(0, idx);
  }

  function packageKey(path) {
    var parts = String(path || "").split("/");
    if (parts.length <= 1) return "";
    if (parts.length === 2) return parts[0];
    return parts[0] + "/" + parts[1];
  }

  function packageLabel(key) {
    return key === "" ? "(root)" : key;
  }

  function shortPackageLabel(key) {
    if (key === "") return "(root)";
    var idx = key.indexOf("/");
    return idx === -1 ? key : key.slice(idx + 1);
  }

  function shortFileLabel(path, pkgKey) {
    if (pkgKey && path.indexOf(pkgKey + "/") === 0) {
      return path.slice(pkgKey.length + 1);
    }
    var idx = path.lastIndexOf("/");
    return idx === -1 ? path : path.slice(idx + 1);
  }

  function fileUrl(path) {
    return "/c/" + encodeURIComponent(cid) + "/file?path=" + encodeURIComponent(path);
  }

  function readColors() {
    var st = getComputedStyle(document.documentElement);
    function v(name, fallback) {
      var val = st.getPropertyValue(name);
      return (val && val.trim()) ? val.trim() : fallback;
    }
    return {
      card: v("--card", "#ffffff"),
      soft: v("--soft", "#f1f4f9"),
      fg: v("--fg", "#0f172a"),
      muted: v("--muted", "#6b7280"),
      line: v("--line", "#e7eaf0"),
      accent: v("--accent", "#3366ff"),
      green: v("--green", "#16a34a"),
      amber: v("--amber", "#d97706"),
      red: v("--red", "#dc2626"),
      font: v("--font", "system-ui, sans-serif"),
      mono: v("--mono", "monospace")
    };
  }

  function isCyclePair(u, v) {
    var gu = state.cycleGroupsOf[u];
    var gv = state.cycleGroupsOf[v];
    if (!gu || !gv) return false;
    for (var i = 0; i < gu.length; i++) {
      if (gv.indexOf(gu[i]) !== -1) return true;
    }
    return false;
  }

  function buildBaseModel(data) {
    var rawNodes = Array.isArray(data && data.nodes) ? data.nodes : [];
    var rawEdges = Array.isArray(data && data.edges) ? data.edges : [];
    var cycles = Array.isArray(data && data.cycles) ? data.cycles : [];
    var external = Array.isArray(data && data.external) ? data.external : [];
    var unresolved = (data && typeof data.unresolved === "number") ? data.unresolved : 0;

    state.cycles = cycles;
    state.external = external;
    state.unresolved = unresolved;
    state.nodeByPath = Object.create(null);
    state.importsOf = Object.create(null);
    state.importedByOf = Object.create(null);
    state.cycleGroupsOf = Object.create(null);
    state.cycleNodeSet = Object.create(null);
    state.packages = [];
    state.pkgByKey = Object.create(null);
    state.expanded = Object.create(null);

    for (var i = 0; i < rawNodes.length; i++) {
      var row = rawNodes[i];
      if (!Array.isArray(row) || !row[0]) continue;
      var p = String(row[0]);
      var inDeg = Number(row[1]) || 0;
      var outDeg = Number(row[2]) || 0;
      state.nodeByPath[p] = {
        path: p,
        top: topFolder(p),
        pkg: packageKey(p),
        importedBy: inDeg,
        imports: outDeg,
        degree: inDeg + outDeg
      };
    }

    var validEdges = [];
    for (var j = 0; j < rawEdges.length; j++) {
      var e = rawEdges[j];
      if (!Array.isArray(e) || e.length < 2) continue;
      var u = String(e[0]);
      var v = String(e[1]);
      if (!u || !v || u === v) continue;
      validEdges.push([u, v]);
      if (!state.importsOf[u]) state.importsOf[u] = [];
      state.importsOf[u].push(v);
      if (!state.importedByOf[v]) state.importedByOf[v] = [];
      state.importedByOf[v].push(u);
      if (!state.nodeByPath[u]) {
        state.nodeByPath[u] = { path: u, top: topFolder(u), pkg: packageKey(u), importedBy: 0, imports: 0, degree: 0 };
      }
      if (!state.nodeByPath[v]) {
        state.nodeByPath[v] = { path: v, top: topFolder(v), pkg: packageKey(v), importedBy: 0, imports: 0, degree: 0 };
      }
    }
    state.rawEdges = validEdges;
    state.totalInternalEdges = validEdges.length;

    Object.keys(state.importsOf).forEach(function (k) { state.importsOf[k].sort(); });
    Object.keys(state.importedByOf).forEach(function (k) { state.importedByOf[k].sort(); });

    Object.keys(state.nodeByPath).forEach(function (k) {
      var n = state.nodeByPath[k];
      var outC = (state.importsOf[k] || []).length;
      var inC = (state.importedByOf[k] || []).length;
      if (n.imports === 0 && outC > 0) n.imports = outC;
      if (n.importedBy === 0 && inC > 0) n.importedBy = inC;
      n.degree = n.importedBy + n.imports;
    });

    for (var c = 0; c < cycles.length; c++) {
      var grp = cycles[c];
      if (!Array.isArray(grp) || grp.length < 2) continue;
      for (var m = 0; m < grp.length; m++) {
        var cp = String(grp[m]);
        if (!state.cycleGroupsOf[cp]) state.cycleGroupsOf[cp] = [];
        state.cycleGroupsOf[cp].push(c);
        state.cycleNodeSet[cp] = true;
      }
    }

    var connectedFiles = [];
    Object.keys(state.nodeByPath).forEach(function (k) {
      var n = state.nodeByPath[k];
      if (n.degree > 0) connectedFiles.push(n);
    });
    state.totalConnectedFiles = connectedFiles.length;

    for (var fi = 0; fi < connectedFiles.length; fi++) {
      var fn = connectedFiles[fi];
      var pk = fn.pkg;
      var pkg = state.pkgByKey[pk];
      if (!pkg) {
        pkg = {
          key: pk,
          top: fn.top,
          label: packageLabel(pk),
          shortLabel: shortPackageLabel(pk),
          files: [],
          internalEdges: 0,
          outEdges: 0,
          inEdges: 0,
          cycleFiles: 0,
          cycleGroups: Object.create(null)
        };
        state.pkgByKey[pk] = pkg;
        state.packages.push(pkg);
      }
      pkg.files.push(fn);
      if (state.cycleNodeSet[fn.path]) {
        pkg.cycleFiles += 1;
        var cgs = state.cycleGroupsOf[fn.path] || [];
        for (var cgi = 0; cgi < cgs.length; cgi++) {
          pkg.cycleGroups[cgs[cgi]] = true;
        }
      }
    }

    state.packages.forEach(function (pkg) {
      pkg.files.sort(function (a, b) {
        if (b.degree !== a.degree) return b.degree - a.degree;
        if (b.importedBy !== a.importedBy) return b.importedBy - a.importedBy;
        return a.path < b.path ? -1 : (a.path > b.path ? 1 : 0);
      });
    });

    for (var ei = 0; ei < validEdges.length; ei++) {
      var su = state.nodeByPath[validEdges[ei][0]];
      var sv = state.nodeByPath[validEdges[ei][1]];
      if (!su || !sv) continue;
      var pu = state.pkgByKey[su.pkg];
      var pv = state.pkgByKey[sv.pkg];
      if (!pu || !pv) continue;
      if (pu.key === pv.key) {
        pu.internalEdges += 1;
      } else {
        pu.outEdges += 1;
        pv.inEdges += 1;
      }
    }

    state.packages.sort(function (a, b) {
      if (a.key === "" && b.key !== "") return -1;
      if (b.key === "" && a.key !== "") return 1;
      var la = a.key.toLowerCase();
      var lb = b.key.toLowerCase();
      return la < lb ? -1 : (la > lb ? 1 : 0);
    });
  }

  function rebuildVisibleGraph() {
    state.visibleItems = [];
    state.visibleItemMap = Object.create(null);
    state.bundledEdges = [];
    state.columns = [];

    if (!state.rawEdges.length || !state.packages.length) {
      if (toggleAllBtn) toggleAllBtn.classList.add("is-off");
      return;
    }

    var ownerOfFile = Object.create(null);
    var topGroups = Object.create(null);
    var anyExpandable = false;
    var allExpanded = true;

    for (var pi = 0; pi < state.packages.length; pi++) {
      var pkg = state.packages[pi];
      if (pkg.files.length > 1) {
        anyExpandable = true;
        if (!state.expanded[pkg.key]) allExpanded = false;
      }
      var colGroupKey = pkg.top;
      if (!topGroups[colGroupKey]) topGroups[colGroupKey] = [];

      var isExp = Boolean(state.expanded[pkg.key]) && pkg.files.length > 1;
      if (!isExp) {
        var itemId = pkg.files.length === 1 ? ("file:" + pkg.files[0].path) : ("pkg:" + pkg.key);
        var singleFile = pkg.files.length === 1 ? pkg.files[0] : null;
        var item = {
          id: itemId,
          kind: singleFile ? "file" : "pkg",
          pkgKey: pkg.key,
          filePath: singleFile ? singleFile.path : null,
          top: pkg.top,
          label: singleFile ? shortFileLabel(singleFile.path, "") : pkg.shortLabel,
          fullLabel: singleFile ? singleFile.path : pkg.label,
          badge: singleFile ? "" : String(pkg.files.length),
          fileCount: pkg.files.length,
          inWeight: singleFile ? singleFile.importedBy : pkg.inEdges,
          outWeight: singleFile ? singleFile.imports : pkg.outEdges,
          hasInternalLoop: pkg.cycleFiles > 0,
          inCrossLoop: false,
          x: 0,
          y: 0,
          w: 96,
          h: 24,
          r: 5
        };
        state.visibleItems.push(item);
        state.visibleItemMap[item.id] = item;
        topGroups[colGroupKey].push(item);
        for (var f0 = 0; f0 < pkg.files.length; f0++) {
          ownerOfFile[pkg.files[f0].path] = item.id;
        }
      } else {
        // Expanded folder: folder header pill (click to collapse) + top connected files (+ overflow bucket if huge).
        var headId = "head:" + pkg.key;
        var headItem = {
          id: headId,
          kind: "pkg-head",
          pkgKey: pkg.key,
          filePath: null,
          top: pkg.top,
          label: "\u2212 " + pkg.shortLabel,
          fullLabel: pkg.label + " (click to collapse)",
          badge: String(pkg.files.length),
          fileCount: pkg.files.length,
          inWeight: pkg.inEdges,
          outWeight: pkg.outEdges,
          hasInternalLoop: pkg.cycleFiles > 0,
          inCrossLoop: false,
          x: 0,
          y: 0,
          w: 104,
          h: 22,
          r: 5
        };
        state.visibleItems.push(headItem);
        state.visibleItemMap[headId] = headItem;
        topGroups[colGroupKey].push(headItem);

        var cap = pkg.files.length > MAX_FILES_PER_EXPANDED ? MAX_FILES_PER_EXPANDED : pkg.files.length;
        for (var f1 = 0; f1 < cap; f1++) {
          var fn = pkg.files[f1];
          var fid = "file:" + fn.path;
          var fItem = {
            id: fid,
            kind: "file",
            pkgKey: pkg.key,
            filePath: fn.path,
            top: pkg.top,
            label: shortFileLabel(fn.path, pkg.key),
            fullLabel: fn.path,
            badge: "",
            fileCount: 1,
            inWeight: fn.importedBy,
            outWeight: fn.imports,
            hasInternalLoop: Boolean(state.cycleNodeSet[fn.path]),
            inCrossLoop: false,
            x: 0,
            y: 0,
            w: 88,
            h: 20,
            r: 4.5
          };
          state.visibleItems.push(fItem);
          state.visibleItemMap[fid] = fItem;
          topGroups[colGroupKey].push(fItem);
          ownerOfFile[fn.path] = fid;
        }
        if (pkg.files.length > cap) {
          var restCount = pkg.files.length - cap;
          var moreId = "more:" + pkg.key;
          var moreItem = {
            id: moreId,
            kind: "pkg-more",
            pkgKey: pkg.key,
            filePath: null,
            top: pkg.top,
            label: "+" + restCount + " more",
            fullLabel: pkg.label + " (+" + restCount + " more files in side panel)",
            badge: "",
            fileCount: restCount,
            inWeight: 0,
            outWeight: 0,
            hasInternalLoop: false,
            inCrossLoop: false,
            x: 0,
            y: 0,
            w: 84,
            h: 20,
            r: 4
          };
          state.visibleItems.push(moreItem);
          state.visibleItemMap[moreId] = moreItem;
          topGroups[colGroupKey].push(moreItem);
          for (var f2 = cap; f2 < pkg.files.length; f2++) {
            ownerOfFile[pkg.files[f2].path] = moreId;
          }
        }
      }
    }

    if (toggleAllBtn) {
      toggleAllBtn.classList.toggle("is-off", !anyExpandable);
      toggleAllBtn.textContent = allExpanded ? "Collapse all" : "Expand all";
    }

    // Aggregate file-to-file edges into bundled edges between distinct visible items.
    var bundleMap = Object.create(null);
    for (var ei = 0; ei < state.rawEdges.length; ei++) {
      var u = state.rawEdges[ei][0];
      var v = state.rawEdges[ei][1];
      var ou = ownerOfFile[u];
      var ov = ownerOfFile[v];
      if (!ou || !ov || ou === ov) continue;
      var bkey = ou + "\x00" + ov;
      var b = bundleMap[bkey];
      if (!b) {
        b = {
          from: state.visibleItemMap[ou],
          to: state.visibleItemMap[ov],
          count: 0,
          cycleCount: 0,
          inCycle: false
        };
        bundleMap[bkey] = b;
        state.bundledEdges.push(b);
      }
      b.count += 1;
      if (isCyclePair(u, v)) {
        b.cycleCount += 1;
      }
    }

    for (var bi = 0; bi < state.bundledEdges.length; bi++) {
      var be = state.bundledEdges[bi];
      if (be.cycleCount > 0) {
        be.inCycle = true;
        be.from.inCrossLoop = true;
        be.to.inCrossLoop = true;
      }
    }

    // Build deterministic columns, splitting any tall top-level folder across sub-columns so nothing stacks into a blob.
    var topKeys = Object.keys(topGroups).sort(function (a, b) {
      if (a === "" && b !== "") return -1;
      if (b === "" && a !== "") return 1;
      var la = a.toLowerCase();
      var lb = b.toLowerCase();
      return la < lb ? -1 : (la > lb ? 1 : 0);
    });

    for (var ti = 0; ti < topKeys.length; ti++) {
      var tk = topKeys[ti];
      var items = topGroups[tk];
      var baseTitle = tk === "" ? "(root)" : tk;
      if (items.length <= MAX_COLUMN_ROWS) {
        state.columns.push({ key: tk, label: baseTitle, items: items, x: 0 });
      } else {
        var numChunks = Math.ceil(items.length / MAX_COLUMN_ROWS);
        var chunkSize = Math.ceil(items.length / numChunks);
        for (var ci = 0; ci < numChunks; ci++) {
          var slice = items.slice(ci * chunkSize, (ci + 1) * chunkSize);
          if (!slice.length) continue;
          var lbl = numChunks > 1 ? (baseTitle + " " + (ci + 1) + "/" + numChunks) : baseTitle;
          state.columns.push({ key: tk + "#" + ci, label: lbl, items: slice, x: 0 });
        }
      }
    }
  }

  function updateNoteAndEmpty() {
    var hasEdges = state.rawEdges.length > 0;
    if (!hasEdges) {
      var msg = isScanned ? "No imports between files found." : "Not scanned yet.";
      if (emptyEl) {
        emptyEl.textContent = msg;
        emptyEl.hidden = false;
      }
      if (noteEl) {
        if (!isScanned) {
          noteEl.textContent = "Not scanned yet.";
        } else if (state.external.length > 0) {
          noteEl.textContent = "0 internal imports \u00b7 " + state.external.length + " outside libraries";
        } else {
          noteEl.textContent = "0 internal imports";
        }
      }
      return;
    }

    if (emptyEl) emptyEl.hidden = true;
    if (noteEl) {
      var nPkgs = state.packages.length;
      var nFiles = state.totalConnectedFiles;
      var nBundles = state.bundledEdges.length;
      var parts = [
        nPkgs + (nPkgs === 1 ? " folder" : " folders"),
        nFiles + (nFiles === 1 ? " file" : " files"),
        nBundles + (nBundles === 1 ? " bundled link" : " bundled links") + " (" + state.totalInternalEdges + " imports)"
      ];
      if (state.cycles.length > 0) {
        parts.push(state.cycles.length + (state.cycles.length === 1 ? " loop" : " loops"));
      }
      parts.push("click a folder to expand");
      noteEl.textContent = parts.join(" \u00b7 ");
    }
  }

  function computeLayout() {
    var rect = wrapEl.getBoundingClientRect();
    var w = Math.max(1, Math.floor(rect.width));
    var h = Math.max(1, Math.floor(rect.height));
    state.width = w;
    state.height = h;

    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var targetW = Math.round(w * dpr);
    var targetH = Math.round(h * dpr);
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    var cols = state.columns;
    if (!cols.length) return;

    var colSpacing = cols.length > 1 ? (w / cols.length) : w;
    var pillW = Math.max(54, Math.min(132, Math.floor(colSpacing * 0.78)));
    var padX = Math.max(pillW * 0.62, Math.min(84, w * 0.08));
    var padTop = 36;
    var padBottom = 22;
    var usableW = Math.max(1, w - 2 * padX);
    var usableH = Math.max(1, h - padTop - padBottom);

    var maxFileIn = 1;
    for (var i = 0; i < state.visibleItems.length; i++) {
      if (state.visibleItems[i].inWeight > maxFileIn) maxFileIn = state.visibleItems[i].inWeight;
    }

    for (var ci = 0; ci < cols.length; ci++) {
      var col = cols[ci];
      col.x = cols.length === 1
        ? w / 2
        : padX + (ci / (cols.length - 1)) * usableW;
      var items = col.items;
      var count = items.length;
      var rowGap = count > 1 ? (usableH / count) : usableH;
      var pillH = Math.max(17, Math.min(25, Math.floor(rowGap * 0.76)));
      for (var ni = 0; ni < count; ni++) {
        var it = items[ni];
        it.x = col.x;
        it.y = count === 1
          ? padTop + usableH / 2
          : padTop + 10 + (ni / (count - 1)) * Math.max(1, usableH - 20);
        it.w = it.kind === "file" ? Math.max(48, pillW - 10) : pillW;
        it.h = pillH;
        it.r = 4.2 + Math.sqrt((it.inWeight || 0) / maxFileIn) * 4.8;
      }
    }
  }

  function edgeEndpoints(e) {
    var fx = e.from.x;
    var fy = e.from.y;
    var tx = e.to.x;
    var ty = e.to.y;
    var fromHalf = (e.from.kind === "file" ? e.from.r + 2 : e.from.w / 2);
    var toHalf = (e.to.kind === "file" ? e.to.r + 2 : e.to.w / 2);
    if (Math.abs(fx - tx) < 2) {
      return { x1: fx + fromHalf, y1: fy, x2: tx + toHalf, y2: ty, sameCol: true };
    }
    if (tx > fx) {
      return { x1: fx + fromHalf, y1: fy, x2: tx - toHalf, y2: ty, sameCol: false };
    }
    return { x1: fx - fromHalf, y1: fy, x2: tx + toHalf, y2: ty, sameCol: false };
  }

  function edgeControlPoint(pts, w) {
    if (pts.sameCol) {
      var dy = Math.abs(pts.y2 - pts.y1);
      var bow = Math.min(54, Math.max(16, dy * 0.25));
      var dir = pts.x1 > w * 0.82 ? -1 : 1;
      return { cx: pts.x1 + dir * bow, cy: (pts.y1 + pts.y2) / 2 };
    }
    var mx = (pts.x1 + pts.x2) / 2;
    var my = (pts.y1 + pts.y2) / 2;
    var dx = pts.x2 - pts.x1;
    var lift = Math.min(28, Math.abs(dx) * 0.07) * (dx > 0 ? -1 : 1);
    return { cx: mx, cy: my + lift };
  }

  function drawArrow(pts, cp, color) {
    var angle = Math.atan2(pts.y2 - cp.cy, pts.x2 - cp.cx);
    var tipX = pts.x2;
    var tipY = pts.y2;
    var headLen = 6;
    ctx.beginPath();
    ctx.moveTo(tipX, tipY);
    ctx.lineTo(tipX - headLen * Math.cos(angle - 0.45), tipY - headLen * Math.sin(angle - 0.45));
    ctx.lineTo(tipX - headLen * Math.cos(angle + 0.45), tipY - headLen * Math.sin(angle + 0.45));
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.fill();
  }

  function drawEdgeCountBadge(pts, cp, count, strokeColor, colors) {
    if (count <= 1) return;
    var mx = 0.25 * pts.x1 + 0.5 * cp.cx + 0.25 * pts.x2;
    var my = 0.25 * pts.y1 + 0.5 * cp.cy + 0.25 * pts.y2;
    var label = "\u00d7" + count;
    ctx.save();
    ctx.font = "600 10px " + colors.mono;
    var tw = ctx.measureText(label).width;
    var bw = tw + 8;
    var bh = 16;
    ctx.fillStyle = colors.card;
    ctx.strokeStyle = strokeColor;
    ctx.lineWidth = 1;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(mx - bw / 2, my - bh / 2, bw, bh, 5);
    else ctx.rect(mx - bw / 2, my - bh / 2, bw, bh);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = colors.fg;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(label, mx, my);
    ctx.restore();
  }

  function currentActiveItemId() {
    if (state.hoverId && state.visibleItemMap[state.hoverId]) return state.hoverId;
    if (state.selectedKind === "file" && state.selectedKey) {
      var fid = "file:" + state.selectedKey;
      if (state.visibleItemMap[fid]) return fid;
      var fn = state.nodeByPath[state.selectedKey];
      if (fn && state.visibleItemMap["pkg:" + fn.pkg]) return "pkg:" + fn.pkg;
    }
    if (state.selectedKind === "pkg" && state.selectedKey !== null) {
      if (state.visibleItemMap["pkg:" + state.selectedKey]) return "pkg:" + state.selectedKey;
      if (state.visibleItemMap["head:" + state.selectedKey]) return "head:" + state.selectedKey;
    }
    return null;
  }

  function drawPillNode(it, isActive, isSelected, isNeighbor, colors) {
    var x = it.x - it.w / 2;
    var y = it.y - it.h / 2;
    ctx.save();
    ctx.globalAlpha = isNeighbor ? 1 : 0.25;

    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(x, y, it.w, it.h, 6);
    else ctx.rect(x, y, it.w, it.h);

    if (it.kind === "pkg-head") {
      ctx.fillStyle = colors.soft;
      ctx.strokeStyle = colors.accent;
    } else if (it.kind === "pkg-more") {
      ctx.fillStyle = colors.soft;
      ctx.strokeStyle = colors.line;
    } else {
      ctx.fillStyle = colors.card;
      ctx.strokeStyle = it.inCrossLoop ? colors.red : colors.accent;
    }
    ctx.lineWidth = (isActive || isSelected) ? 2 : 1.25;
    ctx.fill();
    ctx.stroke();

    // Small internal-loop dot on top-right corner instead of coloring the whole folder red.
    if (it.hasInternalLoop && !it.inCrossLoop) {
      ctx.beginPath();
      ctx.arc(x + it.w - 5, y + 5, 2.6, 0, Math.PI * 2);
      ctx.fillStyle = colors.amber;
      ctx.fill();
    }

    var badgeText = it.badge ? (" " + it.badge) : "";
    ctx.font = (it.kind === "pkg-head" ? "600 " : "500 ") + "11px " + colors.mono;
    var availW = Math.max(16, it.w - 12 - (badgeText ? ctx.measureText(badgeText).width + 4 : 0));
    var maxChars = Math.max(4, Math.floor(availW / 6.6));
    var txt = midEllipsis(it.label, maxChars);

    ctx.textBaseline = "middle";
    if (badgeText) {
      ctx.textAlign = "left";
      ctx.fillStyle = colors.fg;
      ctx.fillText(txt, x + 6, it.y);
      ctx.textAlign = "right";
      ctx.fillStyle = colors.muted;
      ctx.font = "600 10px " + colors.font;
      ctx.fillText(it.badge, x + it.w - 6, it.y);
    } else {
      ctx.textAlign = "center";
      ctx.fillStyle = it.kind === "pkg-more" ? colors.muted : colors.fg;
      ctx.fillText(txt, it.x, it.y);
    }
    ctx.restore();
  }

  function drawFileNode(it, isActive, isSelected, isNeighbor, colors) {
    ctx.save();
    ctx.globalAlpha = isNeighbor ? 1 : 0.24;
    ctx.beginPath();
    ctx.arc(it.x, it.y, it.r, 0, Math.PI * 2);
    ctx.fillStyle = (it.inCrossLoop || it.hasInternalLoop)
      ? colors.red
      : (it.inWeight > 0 ? colors.accent : colors.muted);
    ctx.fill();
    ctx.lineWidth = (isActive || isSelected) ? 2.1 : 1.2;
    ctx.strokeStyle = (isActive || isSelected) ? colors.fg : colors.card;
    ctx.stroke();

    // Draw compact filename label next to expanded file dots when space allows.
    if (state.columns.length <= 10) {
      ctx.font = "500 10.5px " + colors.mono;
      ctx.fillStyle = isActive || isSelected ? colors.fg : colors.muted;
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      var maxC = Math.max(6, Math.floor((it.w - 14) / 6.4));
      ctx.fillText(midEllipsis(it.label, maxC), it.x + it.r + 4, it.y);
    }
    ctx.restore();
  }

  function drawTooltip(it, colors) {
    var extra = it.kind === "pkg" ? (" (" + it.fileCount + " files, click to expand)") : "";
    var text = midEllipsis(it.fullLabel, 46) + extra;
    ctx.save();
    ctx.font = "500 11.5px " + colors.mono;
    var tw = ctx.measureText(text).width;
    var padX = 8;
    var boxW = tw + padX * 2;
    var boxH = 24;
    var anchorOffset = it.kind === "file" ? (it.r + 8) : (it.w / 2 + 8);
    var bx = it.x + anchorOffset;
    var by = it.y - boxH / 2;
    if (bx + boxW > state.width - 8) {
      bx = it.x - anchorOffset - boxW;
    }
    if (bx < 8) bx = 8;
    if (by < 8) by = 8;
    if (by + boxH > state.height - 8) by = state.height - boxH - 8;

    ctx.fillStyle = colors.card;
    ctx.strokeStyle = colors.line;
    ctx.lineWidth = 1;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(bx, by, boxW, boxH, 6);
    else ctx.rect(bx, by, boxW, boxH);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = colors.fg;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(text, bx + padX, by + boxH / 2);
    ctx.restore();
  }

  function draw() {
    var w = state.width;
    var h = state.height;
    if (!w || !h) return;
    var colors = readColors();
    ctx.clearRect(0, 0, w, h);

    if (!state.rawEdges.length || !state.visibleItems.length) return;

    var activeId = currentActiveItemId();
    var activeNeighbors = null;
    if (activeId) {
      activeNeighbors = Object.create(null);
      activeNeighbors[activeId] = true;
      for (var ei = 0; ei < state.bundledEdges.length; ei++) {
        var be = state.bundledEdges[ei];
        if (be.from.id === activeId) activeNeighbors[be.to.id] = true;
        else if (be.to.id === activeId) activeNeighbors[be.from.id] = true;
      }
    }

    // 1. Column guides & headers.
    var cols = state.columns;
    var colGap = cols.length > 1 ? (cols[1].x - cols[0].x) : w;
    var maxChars = Math.max(4, Math.floor((colGap - 8) / 6.5));
    var labelStep = colGap < 44 ? Math.ceil(44 / Math.max(1, colGap)) : 1;

    ctx.save();
    ctx.strokeStyle = colors.line;
    ctx.lineWidth = 1;
    ctx.font = "600 11px " + colors.font;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (var ci = 0; ci < cols.length; ci++) {
      var col = cols[ci];
      ctx.globalAlpha = 0.55;
      ctx.beginPath();
      ctx.moveTo(Math.round(col.x) + 0.5, 28);
      ctx.lineTo(Math.round(col.x) + 0.5, h - 10);
      ctx.stroke();

      if (ci % labelStep === 0 || ci === cols.length - 1) {
        ctx.globalAlpha = 1;
        ctx.fillStyle = colors.muted;
        var lbl = col.label.length > maxChars
          ? col.label.slice(0, Math.max(2, maxChars - 1)) + "\u2026"
          : col.label;
        ctx.fillText(lbl, col.x, 15);
      }
    }
    ctx.restore();

    // 2. Bundled edges (background -> highlighted on top).
    var highlighted = [];
    ctx.save();
    for (var j = 0; j < state.bundledEdges.length; j++) {
      var e = state.bundledEdges[j];
      var isHi = activeId && (e.from.id === activeId || e.to.id === activeId);
      if (isHi) {
        highlighted.push(e);
        continue;
      }
      var pts = edgeEndpoints(e);
      var cp = edgeControlPoint(pts, w);
      var strokeW = Math.min(4.2, 1.0 + Math.log2(e.count + 1) * 0.65);
      ctx.beginPath();
      ctx.moveTo(pts.x1, pts.y1);
      ctx.quadraticCurveTo(cp.cx, cp.cy, pts.x2, pts.y2);
      if (e.inCycle) {
        ctx.strokeStyle = colors.red;
        ctx.lineWidth = strokeW;
        ctx.globalAlpha = activeId ? 0.14 : 0.52;
      } else {
        ctx.strokeStyle = colors.muted;
        ctx.lineWidth = strokeW;
        ctx.globalAlpha = activeId ? 0.06 : 0.26;
      }
      ctx.stroke();
    }

    for (var hi = 0; hi < highlighted.length; hi++) {
      var he = highlighted[hi];
      var hpts = edgeEndpoints(he);
      var hcp = edgeControlPoint(hpts, w);
      var hStroke = he.inCycle
        ? colors.red
        : (he.from.id === activeId ? colors.accent : colors.green);
      var hW = Math.min(4.8, 1.8 + Math.log2(he.count + 1) * 0.65);
      ctx.beginPath();
      ctx.moveTo(hpts.x1, hpts.y1);
      ctx.quadraticCurveTo(hcp.cx, hcp.cy, hpts.x2, hpts.y2);
      ctx.strokeStyle = hStroke;
      ctx.lineWidth = hW;
      ctx.globalAlpha = 0.92;
      ctx.stroke();
      drawArrow(hpts, hcp, hStroke);
      drawEdgeCountBadge(hpts, hcp, he.count, hStroke, colors);
    }
    ctx.restore();

    // 3. Visible nodes (folder pills + file dots).
    for (var ni = 0; ni < state.visibleItems.length; ni++) {
      var it = state.visibleItems[ni];
      var isAct = it.id === activeId;
      var isSel = (state.selectedKind === "file" && it.filePath === state.selectedKey) ||
                  (state.selectedKind === "pkg" && (it.kind === "pkg" || it.kind === "pkg-head") && it.pkgKey === state.selectedKey);
      var isNeigh = !activeNeighbors || Boolean(activeNeighbors[it.id]);
      if (it.kind === "file") {
        drawFileNode(it, isAct, isSel, isNeigh, colors);
      } else {
        drawPillNode(it, isAct, isSel, isNeigh, colors);
      }
    }

    // 4. Hover tooltip.
    if (state.hoverId && state.visibleItemMap[state.hoverId]) {
      drawTooltip(state.visibleItemMap[state.hoverId], colors);
    }
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function makeSection(headingText, listEl) {
    var sec = el("div", "g-sec");
    sec.appendChild(el("div", "g-sec-head", headingText));
    sec.appendChild(listEl);
    return sec;
  }

  function makeFileButtonRow(path, rightText, isLoop) {
    var btn = el("button", "g-row");
    btn.type = "button";
    btn.title = path;
    btn.appendChild(el("span", "g-row-name", midEllipsis(path, 30)));
    var meta = el("span", "g-row-meta");
    if (isLoop) meta.appendChild(el("span", "tag bad", "loop"));
    if (rightText !== "") meta.appendChild(el("span", "", rightText));
    btn.appendChild(meta);
    btn.addEventListener("click", function () {
      selectFile(path, true);
    });
    return btn;
  }

  function makePackageButtonRow(pkg, rightText, onClick) {
    var btn = el("button", "g-row");
    btn.type = "button";
    btn.title = pkg.label + " (" + pkg.files.length + " files)";
    var prefix = state.expanded[pkg.key] ? "\u2212 " : "+ ";
    btn.appendChild(el("span", "g-row-name", midEllipsis((pkg.files.length > 1 ? prefix : "") + pkg.label, 28)));
    var meta = el("span", "g-row-meta");
    if (pkg.cycleFiles > 0) meta.appendChild(el("span", "tag warn", "loop"));
    meta.appendChild(el("span", "", rightText));
    btn.appendChild(meta);
    btn.addEventListener("click", onClick);
    return btn;
  }

  function refreshGraphLayout() {
    rebuildVisibleGraph();
    updateNoteAndEmpty();
    computeLayout();
    renderSidePanel();
    draw();
  }

  function toggleFolder(pkgKey, alsoSelect) {
    var pkg = state.pkgByKey[pkgKey];
    if (!pkg) return;
    if (pkg.files.length === 1) {
      selectFile(pkg.files[0].path, false);
      return;
    }
    state.expanded[pkgKey] = !state.expanded[pkgKey];
    if (alsoSelect) {
      state.selectedKind = "pkg";
      state.selectedKey = pkgKey;
    }
    refreshGraphLayout();
  }

  function selectPackage(pkgKey) {
    state.selectedKind = "pkg";
    state.selectedKey = pkgKey;
    renderSidePanel();
    draw();
  }

  function selectFile(path, autoExpandFolder) {
    if (!path) {
      state.selectedKind = null;
      state.selectedKey = null;
      renderSidePanel();
      draw();
      return;
    }
    var fn = state.nodeByPath[path];
    if (autoExpandFolder && fn && state.pkgByKey[fn.pkg] && state.pkgByKey[fn.pkg].files.length > 1 && !state.expanded[fn.pkg]) {
      state.expanded[fn.pkg] = true;
      state.selectedKind = "file";
      state.selectedKey = path;
      refreshGraphLayout();
      return;
    }
    state.selectedKind = "file";
    state.selectedKey = path;
    renderSidePanel();
    draw();
  }

  function clearSelection() {
    state.selectedKind = null;
    state.selectedKey = null;
    renderSidePanel();
    draw();
  }

  function renderSidePanel() {
    var frag = document.createDocumentFragment();

    // 1. Default overview: Folders/packages, Most imported files, Outside libraries.
    if (!state.selectedKind) {
      var head = el("div", "g-panel-head");
      head.appendChild(el("div", "g-panel-title", "Graph overview"));
      if (state.unresolved > 0) {
        head.appendChild(el("span", "tag", state.unresolved + " unresolved"));
      }
      frag.appendChild(head);

      var pkgList = el("div", "g-list");
      if (state.packages.length) {
        var sortedPkgs = state.packages.slice().sort(function (a, b) {
          if (b.files.length !== a.files.length) return b.files.length - a.files.length;
          return a.label < b.label ? -1 : 1;
        });
        for (var pi = 0; pi < sortedPkgs.length; pi++) {
          (function (pkg) {
            pkgList.appendChild(
              makePackageButtonRow(
                pkg,
                pkg.files.length + (pkg.files.length === 1 ? " file" : " files"),
                function () {
                  if (pkg.files.length > 1 && !state.expanded[pkg.key]) {
                    state.expanded[pkg.key] = true;
                    state.selectedKind = "pkg";
                    state.selectedKey = pkg.key;
                    refreshGraphLayout();
                  } else if (pkg.files.length === 1) {
                    selectFile(pkg.files[0].path, false);
                  } else {
                    selectPackage(pkg.key);
                  }
                }
              )
            );
          })(sortedPkgs[pi]);
        }
      } else {
        pkgList.appendChild(el("div", "g-empty", isScanned ? "No folders with imports." : "Not scanned yet."));
      }
      frag.appendChild(makeSection("Folders (" + state.packages.length + ")", pkgList));

      var topFiles = Object.keys(state.nodeByPath).map(function (k) {
        return state.nodeByPath[k];
      }).filter(function (n) {
        return n.degree > 0;
      });
      topFiles.sort(function (a, b) {
        if (b.importedBy !== a.importedBy) return b.importedBy - a.importedBy;
        if (b.imports !== a.imports) return b.imports - a.imports;
        return a.path < b.path ? -1 : (a.path > b.path ? 1 : 0);
      });
      topFiles = topFiles.slice(0, TOP_LIMIT);

      var impList = el("div", "g-list");
      if (topFiles.length) {
        for (var i = 0; i < topFiles.length; i++) {
          var nf = topFiles[i];
          impList.appendChild(
            makeFileButtonRow(nf.path, String(nf.importedBy), Boolean(state.cycleNodeSet[nf.path]))
          );
        }
      } else {
        impList.appendChild(el("div", "g-empty", isScanned ? "No imports between files found." : "Not scanned yet."));
      }
      frag.appendChild(makeSection("Most imported files", impList));

      var extList = el("div", "g-list");
      var topExt = state.external.slice(0, TOP_LIMIT);
      if (topExt.length) {
        for (var j = 0; j < topExt.length; j++) {
          var row = topExt[j];
          if (!Array.isArray(row) || !row[0]) continue;
          var mod = String(row[0]);
          var cnt = Number(row[1]) || 0;
          var item = el("div", "g-row g-row-static");
          item.title = mod;
          item.appendChild(el("span", "g-row-name", midEllipsis(mod, 26)));
          item.appendChild(el("span", "g-row-meta", cnt + (cnt === 1 ? " file" : " files")));
          extList.appendChild(item);
        }
      } else {
        extList.appendChild(el("div", "g-empty", isScanned ? "No outside libraries found." : "Not scanned yet."));
      }
      frag.appendChild(makeSection("Outside libraries", extList));

      sideEl.replaceChildren(frag);
      return;
    }

    // 2. Selected folder/package view.
    if (state.selectedKind === "pkg") {
      var selPkg = state.pkgByKey[state.selectedKey];
      if (!selPkg) {
        clearSelection();
        return;
      }
      var pHead = el("div", "g-panel-head");
      var pTitle = el("div", "g-panel-title mono", midEllipsis(selPkg.label, 28));
      pTitle.title = selPkg.label;
      pHead.appendChild(pTitle);
      var pClear = el("button", "chip sm", "Clear");
      pClear.type = "button";
      pClear.addEventListener("click", clearSelection);
      pHead.appendChild(pClear);
      frag.appendChild(pHead);

      var pMeta = el("div", "g-panel-meta");
      pMeta.appendChild(
        el(
          "span",
          "g-panel-meta-text",
          selPkg.files.length + " files \u00b7 " + selPkg.internalEdges + " internal \u00b7 " +
          selPkg.outEdges + " out \u00b7 " + selPkg.inEdges + " in"
        )
      );
      var pActs = el("div", "g-panel-actions");
      if (selPkg.files.length > 1) {
        var isExpNow = Boolean(state.expanded[selPkg.key]);
        var expBtn = el("button", "btn sm", isExpNow ? "Collapse" : "Expand");
        expBtn.type = "button";
        expBtn.addEventListener("click", function () {
          toggleFolder(selPkg.key, true);
        });
        pActs.appendChild(expBtn);
      }
      pMeta.appendChild(pActs);
      frag.appendChild(pMeta);

      var fList = el("div", "g-list");
      for (var fi = 0; fi < selPkg.files.length; fi++) {
        var fnode = selPkg.files[fi];
        fList.appendChild(
          makeFileButtonRow(fnode.path, fnode.importedBy + " in", Boolean(state.cycleNodeSet[fnode.path]))
        );
      }
      frag.appendChild(makeSection("Files in folder (" + selPkg.files.length + ")", fList));

      // Connected folders summary.
      var neighCounts = Object.create(null);
      for (var ei = 0; ei < state.rawEdges.length; ei++) {
        var eu = state.nodeByPath[state.rawEdges[ei][0]];
        var ev = state.nodeByPath[state.rawEdges[ei][1]];
        if (!eu || !ev || eu.pkg === ev.pkg) continue;
        if (eu.pkg === selPkg.key) {
          if (!neighCounts[ev.pkg]) neighCounts[ev.pkg] = { out: 0, inC: 0 };
          neighCounts[ev.pkg].out += 1;
        } else if (ev.pkg === selPkg.key) {
          if (!neighCounts[eu.pkg]) neighCounts[eu.pkg] = { out: 0, inC: 0 };
          neighCounts[eu.pkg].inC += 1;
        }
      }
      var neighKeys = Object.keys(neighCounts).sort(function (a, b) {
        var ta = neighCounts[a].out + neighCounts[a].inC;
        var tb = neighCounts[b].out + neighCounts[b].inC;
        return tb - ta;
      });
      var nList = el("div", "g-list");
      if (neighKeys.length) {
        for (var nk = 0; nk < neighKeys.length; nk++) {
          (function (otherKey) {
            var otherPkg = state.pkgByKey[otherKey];
            if (!otherPkg) return;
            var nc = neighCounts[otherKey];
            var desc = (nc.out ? (nc.out + " out") : "") + (nc.out && nc.inC ? ", " : "") + (nc.inC ? (nc.inC + " in") : "");
            nList.appendChild(makePackageButtonRow(otherPkg, desc, function () { selectPackage(otherKey); }));
          })(neighKeys[nk]);
        }
      } else {
        nList.appendChild(el("div", "g-empty", "No cross-folder imports."));
      }
      frag.appendChild(makeSection("Connected folders (" + neighKeys.length + ")", nList));

      sideEl.replaceChildren(frag);
      return;
    }

    // 3. Selected file view.
    var sel = state.selectedKey;
    var importsList = state.importsOf[sel] || [];
    var importedByList = state.importedByOf[sel] || [];

    var sHead = el("div", "g-panel-head");
    var sTitle = el("div", "g-panel-title mono", midEllipsis(sel, 30));
    sTitle.title = sel;
    sHead.appendChild(sTitle);
    var clearBtn = el("button", "chip sm", "Clear");
    clearBtn.type = "button";
    clearBtn.addEventListener("click", clearSelection);
    sHead.appendChild(clearBtn);
    frag.appendChild(sHead);

    var metaBar = el("div", "g-panel-meta");
    var metaText = importsList.length + " imports \u00b7 " + importedByList.length + " imported by";
    metaBar.appendChild(el("span", "g-panel-meta-text", metaText));
    var acts = el("div", "g-panel-actions");
    if (state.cycleNodeSet[sel]) {
      acts.appendChild(el("span", "tag bad", "In loop"));
    }
    var link = el("a", "btn sm", "Open file page");
    link.href = fileUrl(sel);
    link.title = "Open file page for " + sel;
    acts.appendChild(link);
    metaBar.appendChild(acts);
    frag.appendChild(metaBar);

    var outList = el("div", "g-list");
    if (importsList.length) {
      for (var oi = 0; oi < importsList.length; oi++) {
        var target = importsList[oi];
        outList.appendChild(makeFileButtonRow(target, "", isCyclePair(sel, target)));
      }
    } else {
      outList.appendChild(el("div", "g-empty", "Imports no internal files."));
    }
    frag.appendChild(makeSection("Imports (" + importsList.length + ")", outList));

    var inList = el("div", "g-list");
    if (importedByList.length) {
      for (var ii = 0; ii < importedByList.length; ii++) {
        var caller = importedByList[ii];
        inList.appendChild(makeFileButtonRow(caller, "", isCyclePair(caller, sel)));
      }
    } else {
      inList.appendChild(el("div", "g-empty", "Not imported by other files."));
    }
    frag.appendChild(makeSection("Imported by (" + importedByList.length + ")", inList));

    sideEl.replaceChildren(frag);
  }

  function hitTest(clientX, clientY) {
    var rect = canvas.getBoundingClientRect();
    var mx = clientX - rect.left;
    var my = clientY - rect.top;
    var best = null;
    var bestD2 = Infinity;
    for (var i = 0; i < state.visibleItems.length; i++) {
      var it = state.visibleItems[i];
      if (it.kind === "file") {
        var dx = mx - it.x;
        var dy = my - it.y;
        var d2 = dx * dx + dy * dy;
        var hitR = Math.max(it.r + 7, 13);
        if (d2 <= hitR * hitR && d2 < bestD2) {
          best = it;
          bestD2 = d2;
        }
      } else {
        var hw = it.w / 2 + 3;
        var hh = it.h / 2 + 3;
        if (mx >= it.x - hw && mx <= it.x + hw && my >= it.y - hh && my <= it.y + hh) {
          var pdx = mx - it.x;
          var pdy = my - it.y;
          var pd2 = pdx * pdx + pdy * pdy;
          if (pd2 < bestD2) {
            best = it;
            bestD2 = pd2;
          }
        }
      }
    }
    return best;
  }

  canvas.addEventListener("mousemove", function (e) {
    if (!state.visibleItems.length) return;
    var hit = hitTest(e.clientX, e.clientY);
    var next = hit ? hit.id : null;
    if (next !== state.hoverId) {
      state.hoverId = next;
      canvas.style.cursor = next ? "pointer" : "default";
      draw();
    }
  });

  canvas.addEventListener("mouseleave", function () {
    if (state.hoverId !== null) {
      state.hoverId = null;
      canvas.style.cursor = "default";
      draw();
    }
  });

  canvas.addEventListener("click", function (e) {
    if (!state.visibleItems.length) return;
    var hit = hitTest(e.clientX, e.clientY);
    if (!hit) {
      if (state.selectedKind !== null) clearSelection();
      return;
    }
    if (hit.kind === "file" && hit.filePath) {
      selectFile(hit.filePath, false);
    } else if (hit.kind === "pkg") {
      toggleFolder(hit.pkgKey, true);
    } else if (hit.kind === "pkg-head") {
      toggleFolder(hit.pkgKey, true);
    } else if (hit.kind === "pkg-more") {
      selectPackage(hit.pkgKey);
    }
  });

  if (toggleAllBtn) {
    toggleAllBtn.addEventListener("click", function () {
      var expandNeeded = false;
      for (var i = 0; i < state.packages.length; i++) {
        if (state.packages[i].files.length > 1 && !state.expanded[state.packages[i].key]) {
          expandNeeded = true;
          break;
        }
      }
      for (var j = 0; j < state.packages.length; j++) {
        if (state.packages[j].files.length > 1) {
          state.expanded[state.packages[j].key] = expandNeeded;
        }
      }
      refreshGraphLayout();
    });
  }

  document.addEventListener("codestats:theme", function () {
    draw();
  });

  if (typeof ResizeObserver !== "undefined") {
    var ro = new ResizeObserver(function () {
      computeLayout();
      draw();
    });
    ro.observe(wrapEl);
  } else {
    window.addEventListener("resize", function () {
      computeLayout();
      draw();
    });
  }

  async function init() {
    var getter = window.cs && typeof window.cs.get === "function" ? window.cs.get : null;
    var data = getter ? await getter("/api/graph?id=" + encodeURIComponent(cid)) : null;
    if (data && ((data.nodes && data.nodes.length) || (data.edges && data.edges.length) || (data.external && data.external.length))) {
      isScanned = true;
    }
    buildBaseModel(data || {});
    rebuildVisibleGraph();
    updateNoteAndEmpty();
    renderSidePanel();
    computeLayout();
    draw();
  }

  init();
})();
