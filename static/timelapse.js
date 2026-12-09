/* Codebase Time-lapse player (PAGES 6, R26, R49, R52, W30). */
(function () {
  "use strict";

  var BASE_INTERVAL_MS = 400; // 1x = 400 ms/frame, 2x = 200 ms, 4x = 100 ms (W30-11, R52)

  var root = document.getElementById("tl-root");
  if (!root) return;

  var stageEl = document.getElementById("tl-stage");
  var canvas = document.getElementById("tl-canvas");
  var emptyEl = document.getElementById("tl-empty");
  var playBtn = document.getElementById("tl-play");
  var playLbl = playBtn ? playBtn.querySelector(".tl-play-lbl") : null;
  var slider = document.getElementById("tl-slider");
  var readoutEl = document.getElementById("tl-readout");
  var hoverEl = document.getElementById("tl-hover");
  var speedBtns = root.querySelectorAll("[data-tl-speed]");

  var cfg = { cid: root.getAttribute("data-cid") || "", hasHistory: false, extColor: {}, extLang: {} };
  var cfgEl = document.getElementById("tl-config");
  if (cfgEl && cfgEl.textContent) {
    try {
      var parsed = JSON.parse(cfgEl.textContent);
      if (parsed && typeof parsed === "object") {
        cfg = Object.assign(cfg, parsed);
      }
    } catch (e) {}
  }

  var cid = cfg.cid || root.getAttribute("data-cid") || "";
  if (!cid || !cfg.hasHistory || !canvas || !stageEl) return;

  var frames = [];
  var snapshots = [];
  var changedSets = [];
  var peak = Object.create(null);
  var treeItems = [];
  var rects = [];
  var layoutW = 0;
  var layoutH = 0;
  var totalCommits = 0;
  var currentIdx = 0;
  var speed = 1;
  var playing = false;
  var timer = null;
  var hoveredId = null;
  var palette = readPalette();

  function readPalette() {
    var st = getComputedStyle(document.documentElement);
    var langs = [];
    for (var i = 0; i < 6; i++) {
      langs.push((st.getPropertyValue("--lang-" + i) || "").trim() || "#3366ff");
    }
    return {
      langs: langs,
      soft: (st.getPropertyValue("--soft") || "").trim() || "#f1f4f9",
      card: (st.getPropertyValue("--card") || "").trim() || "#ffffff",
      line: (st.getPropertyValue("--line") || "").trim() || "#e7eaf0",
      fg: (st.getPropertyValue("--fg") || "").trim() || "#0f172a",
      muted: (st.getPropertyValue("--muted") || "").trim() || "#6b7280",
      accent: (st.getPropertyValue("--accent") || "").trim() || "#3366ff"
    };
  }

  function fmtInt(n) {
    return Number(n || 0).toLocaleString("en-US");
  }

  function fmtDate(ts) {
    var v = Number(ts);
    if (!Number.isFinite(v) || v <= 0) return "\u2013";
    var d = new Date(v * 1000);
    if (isNaN(d.getTime())) return "\u2013";
    var y = d.getFullYear();
    var m = String(d.getMonth() + 1).padStart(2, "0");
    var day = String(d.getDate()).padStart(2, "0");
    return y + "-" + m + "-" + day;
  }

  function extOf(path) {
    var slash = path.lastIndexOf("/");
    var name = slash >= 0 ? path.slice(slash + 1) : path;
    var dot = name.lastIndexOf(".");
    if (dot <= 0) return "";
    return name.slice(dot).toLowerCase();
  }

  function baseName(path) {
    var slash = path.lastIndexOf("/");
    return slash >= 0 ? path.slice(slash + 1) : path;
  }

  function setEmpty(msg) {
    if (emptyEl) {
      emptyEl.textContent = msg;
      emptyEl.hidden = false;
    }
    if (playBtn) playBtn.disabled = true;
    if (slider) slider.disabled = true;
    for (var i = 0; i < speedBtns.length; i++) {
      speedBtns[i].disabled = true;
    }
    if (hoverEl) hoverEl.textContent = "\u2013";
  }

  function rebuildSnapshots(rawFrames) {
    frames = rawFrames;
    snapshots = [];
    changedSets = [];
    peak = Object.create(null);

    var cur = Object.create(null);
    for (var i = 0; i < frames.length; i++) {
      var fr = frames[i] || {};
      if (i === 0) {
        cur = Object.create(null);
      }
      var dels = Array.isArray(fr.del) ? fr.del : [];
      for (var d = 0; d < dels.length; d++) {
        delete cur[dels[d]];
      }
      var chg = new Set();
      var sets = fr.set && typeof fr.set === "object" ? fr.set : {};
      var keys = Object.keys(sets);
      for (var k = 0; k < keys.length; k++) {
        var p = keys[k];
        var n = Number(sets[p]) || 0;
        if (n > 0) {
          cur[p] = n;
          chg.add(p);
          if (!peak[p] || n > peak[p]) {
            peak[p] = n;
          }
        } else {
          delete cur[p];
        }
      }
      var copy = Object.create(null);
      var curKeys = Object.keys(cur);
      for (var c = 0; c < curKeys.length; c++) {
        var cp = curKeys[c];
        copy[cp] = cur[cp];
        if (!peak[cp] || cur[cp] > peak[cp]) {
          peak[cp] = cur[cp];
        }
      }
      snapshots.push(copy);
      changedSets.push(chg);
    }

    var last = frames[frames.length - 1] || {};
    var lastN = Number(last.n);
    totalCommits = Number.isFinite(lastN) && lastN > 0 ? lastN : frames.length;
  }

  function buildTree(peakMap) {
    var rootNode = { id: "", childrenMap: Object.create(null), files: [] };
    var paths = Object.keys(peakMap).sort();
    for (var i = 0; i < paths.length; i++) {
      var path = paths[i];
      var val = peakMap[path];
      if (!(val > 0)) continue;
      var parts = path.split("/");
      var node = rootNode;
      for (var j = 0; j < parts.length - 1; j++) {
        var seg = parts[j];
        var nextId = node.id ? node.id + "/" + seg : seg;
        if (!node.childrenMap[seg]) {
          node.childrenMap[seg] = { id: nextId, childrenMap: Object.create(null), files: [] };
        }
        node = node.childrenMap[seg];
      }
      node.files.push({ id: path, value: val });
    }

    function toItems(folderNode) {
      var items = [];
      var subKeys = Object.keys(folderNode.childrenMap).sort();
      for (var i = 0; i < subKeys.length; i++) {
        var sub = folderNode.childrenMap[subKeys[i]];
        var children = toItems(sub);
        if (children.length === 0) continue;
        var sum = 0;
        for (var c = 0; c < children.length; c++) {
          sum += children[c].value;
        }
        items.push({ id: sub.id, value: sum, children: children });
      }
      folderNode.files.sort(function (a, b) {
        return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
      });
      for (var f = 0; f < folderNode.files.length; f++) {
        items.push(folderNode.files[f]);
      }
      return items;
    }

    return toItems(rootNode);
  }

  function ensureLayout() {
    if (!window.Treemap || typeof window.Treemap.layout !== "function") return false;
    var box = stageEl.getBoundingClientRect();
    var w = Math.floor(box.width);
    var h = Math.floor(box.height);
    if (w <= 0 || h <= 0) return false;
    if (w !== layoutW || h !== layoutH || rects.length === 0) {
      layoutW = w;
      layoutH = h;
      rects = window.Treemap.layout(treeItems, w, h) || [];
    }
    return true;
  }

  function activeGroupsFor(snap) {
    var set = new Set();
    var keys = Object.keys(snap);
    for (var i = 0; i < keys.length; i++) {
      if (!(snap[keys[i]] > 0)) continue;
      var parts = keys[i].split("/");
      var acc = "";
      for (var j = 0; j < parts.length - 1; j++) {
        acc = acc ? acc + "/" + parts[j] : parts[j];
        set.add(acc);
      }
    }
    return set;
  }

  function updateReadout(idx) {
    if (!readoutEl || !frames[idx]) return;
    var fr = frames[idx];
    var n = Number(fr.n) || (idx + 1);
    var lines = Number(fr.total) || 0;
    readoutEl.textContent =
      fmtDate(fr.ts) +
      " \u00b7 commit " +
      fmtInt(n) +
      " of " +
      fmtInt(totalCommits) +
      " \u00b7 " +
      fmtInt(lines) +
      " lines";
  }

  function updateHoverCaption() {
    if (!hoverEl) return;
    var snap = snapshots[currentIdx] || {};
    if (hoveredId && snap[hoveredId] > 0) {
      var ext = extOf(hoveredId);
      var lang = cfg.extLang && cfg.extLang[ext] ? cfg.extLang[ext] : "";
      hoverEl.textContent =
        hoveredId + " \u00b7 " + fmtInt(snap[hoveredId]) + " lines" + (lang ? " (" + lang + ")" : "");
    } else {
      hoverEl.textContent = "Hover a file to inspect";
    }
  }

  function drawCurrent() {
    if (!frames.length) return;
    updateReadout(currentIdx);
    updateHoverCaption();
    if (slider) {
      slider.value = String(currentIdx);
    }

    if (!ensureLayout()) return;
    if (!window.Treemap || typeof window.Treemap.draw !== "function") return;

    var snap = snapshots[currentIdx] || {};
    var changed = changedSets[currentIdx] || new Set();
    var groups = activeGroupsFor(snap);

    function colourOf(rect) {
      if (rect.isGroup) {
        return groups.has(rect.id) ? palette.soft : null;
      }
      var cur = snap[rect.id] || 0;
      if (cur <= 0) return null;
      var ext = extOf(rect.id);
      var idx = cfg.extColor && Object.prototype.hasOwnProperty.call(cfg.extColor, ext)
        ? cfg.extColor[ext]
        : 0;
      return palette.langs[idx % palette.langs.length];
    }

    function labelOf(rect) {
      if (rect.isGroup) {
        return groups.has(rect.id) ? baseName(rect.id) : null;
      }
      if (!(snap[rect.id] > 0)) return null;
      return baseName(rect.id);
    }

    function scaleOf(rect) {
      if (rect.isGroup) {
        return groups.has(rect.id) ? 1 : 0;
      }
      var cur = snap[rect.id] || 0;
      if (cur <= 0) return 0;
      var pk = peak[rect.id] || cur;
      return Math.max(0, Math.min(1, cur / pk));
    }

    var activeHover = hoveredId && snap[hoveredId] > 0 ? hoveredId : null;
    window.Treemap.draw(canvas, rects, colourOf, labelOf, {
      scaleOf: scaleOf,
      hoverId: activeHover,
      selectedId: null
    });

    // Subtle highlight outline on files that changed in this frame (W30-10).
    if (currentIdx > 0 && changed.size > 0 && layoutW > 0 && layoutH > 0 && canvas.width > 0 && canvas.height > 0) {
      var ctx = canvas.getContext("2d");
      if (ctx) {
        var sx = canvas.width / layoutW;
        var sy = canvas.height / layoutH;
        ctx.save();
        ctx.setTransform(sx, 0, 0, sy, 0, 0);
        ctx.strokeStyle = palette.fg;
        ctx.globalAlpha = 0.42;
        ctx.lineWidth = 1.5;
        for (var i = 0; i < rects.length; i++) {
          var r = rects[i];
          if (!r.isGroup && changed.has(r.id) && (snap[r.id] || 0) > 0 && r.w >= 4 && r.h >= 4) {
            ctx.strokeRect(r.x + 1, r.y + 1, Math.max(0, r.w - 2), Math.max(0, r.h - 2));
          }
        }
        ctx.restore();
      }
    }
  }

  function setPlaying(next) {
    playing = Boolean(next);
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
    if (playBtn) {
      playBtn.setAttribute("data-playing", playing ? "1" : "0");
      playBtn.setAttribute("aria-pressed", playing ? "true" : "false");
    }
    if (playLbl) {
      playLbl.textContent = playing ? "Pause" : "Play";
    }
    if (playing) {
      if (frames.length <= 1) {
        setPlaying(false);
        return;
      }
      if (currentIdx >= frames.length - 1) {
        currentIdx = 0;
        drawCurrent();
      }
      var delay = Math.max(40, Math.round(BASE_INTERVAL_MS / speed));
      timer = setInterval(function () {
        if (currentIdx + 1 >= frames.length) {
          setPlaying(false);
          return;
        }
        currentIdx += 1;
        drawCurrent();
        if (currentIdx >= frames.length - 1) {
          setPlaying(false);
        }
      }, delay);
    }
  }

  function hitTest(clientX, clientY) {
    if (!rects.length) return null;
    var box = canvas.getBoundingClientRect();
    var mx = clientX - box.left;
    var my = clientY - box.top;
    var snap = snapshots[currentIdx] || {};
    for (var i = rects.length - 1; i >= 0; i--) {
      var r = rects[i];
      if (r.isGroup) continue;
      if (!(snap[r.id] > 0)) continue;
      if (mx >= r.x && mx <= r.x + r.w && my >= r.y && my <= r.y + r.h) {
        return r.id;
      }
    }
    return null;
  }

  if (playBtn) {
    playBtn.addEventListener("click", function () {
      if (!frames.length) return;
      setPlaying(!playing);
    });
  }

  if (slider) {
    slider.addEventListener("input", function () {
      if (!frames.length) return;
      var val = parseInt(slider.value, 10);
      if (!Number.isFinite(val)) return;
      currentIdx = Math.max(0, Math.min(frames.length - 1, val));
      drawCurrent();
      if (playing && currentIdx >= frames.length - 1) {
        setPlaying(false);
      }
    });
  }

  for (var s = 0; s < speedBtns.length; s++) {
    speedBtns[s].addEventListener("click", function (e) {
      var btn = e.currentTarget;
      var val = Number(btn.getAttribute("data-tl-speed")) || 1;
      speed = val;
      for (var j = 0; j < speedBtns.length; j++) {
        var active = speedBtns[j] === btn;
        speedBtns[j].classList.toggle("on", active);
        speedBtns[j].setAttribute("aria-pressed", active ? "true" : "false");
      }
      if (playing) {
        setPlaying(true);
      }
    });
  }

  canvas.addEventListener("mousemove", function (e) {
    if (!frames.length) return;
    var hit = hitTest(e.clientX, e.clientY);
    if (hit !== hoveredId) {
      hoveredId = hit;
      drawCurrent();
    }
  });

  canvas.addEventListener("mouseleave", function () {
    if (hoveredId !== null) {
      hoveredId = null;
      drawCurrent();
    }
  });

  document.addEventListener("codestats:theme", function () {
    palette = readPalette();
    drawCurrent();
  });

  if (typeof ResizeObserver === "function") {
    var ro = new ResizeObserver(function () {
      if (!frames.length) return;
      var box = stageEl.getBoundingClientRect();
      var w = Math.floor(box.width);
      var h = Math.floor(box.height);
      if (w > 0 && h > 0 && (w !== layoutW || h !== layoutH)) {
        drawCurrent();
      }
    });
    ro.observe(stageEl);
  } else {
    window.addEventListener("resize", function () {
      if (frames.length) drawCurrent();
    });
  }

  async function boot() {
    if (!window.cs || typeof window.cs.get !== "function") return;
    var data = await window.cs.get("/api/timelapse?id=" + encodeURIComponent(cid));
    var rawFrames = data && Array.isArray(data.frames) ? data.frames : [];
    if (!rawFrames.length) {
      setEmpty("Needs a git history.");
      return;
    }
    rebuildSnapshots(rawFrames);
    treeItems = buildTree(peak);
    if (!treeItems.length) {
      setEmpty("Needs a git history.");
      return;
    }
    currentIdx = frames.length - 1;
    if (slider) {
      slider.min = "0";
      slider.max = String(frames.length - 1);
      slider.value = String(currentIdx);
    }
    if (emptyEl) emptyEl.hidden = true;
    drawCurrent();
  }

  boot();
})();
