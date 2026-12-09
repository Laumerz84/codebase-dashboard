/* Ctrl+K command palette (PAGES 2, CONTRACTS 9, R20, R22, R26, W40-11). */
(function () {
  "use strict";

  var MAX_MATCHES = 10;
  var ACTION_IDX = 10;
  var KIND_LABELS = {
    codebase: "Codebase",
    page: "Page",
    feature: "Feature",
    part: "Part",
    file: "File"
  };
  var KIND_BONUS = {
    codebase: 40,
    page: 30,
    feature: 20,
    part: 15,
    file: 0
  };
  var DRIVE_OR_UNC_RE = /^(?:[A-Za-z]:[\\/]|\\\\)/;

  var overlay = document.getElementById("palette");
  var input = document.getElementById("palette-input");
  var rowsList = document.getElementById("palette-rows");
  if (!overlay || !input || !rowsList) return;

  var rowEls = Array.prototype.slice.call(rowsList.querySelectorAll("li.palette-row"));
  if (rowEls.length < 11) return;

  var items = null; // null = not fetched yet; array of {kind, label, sub, url, ll, sl}
  var loading = false;
  var rowUrls = new Array(11);
  var selectable = [ACTION_IDX];
  var activeIdx = ACTION_IDX;
  var openerEl = null;

  function safeUrl(url) {
    return typeof url === "string" && url.charAt(0) === "/" && url.charAt(1) !== "/";
  }

  function midEllipsis(text, maxLen) {
    if (!text || text.length <= maxLen) return text || "";
    var head = Math.max(6, Math.floor((maxLen - 1) * 0.4));
    var tail = Math.max(6, maxLen - 1 - head);
    return text.slice(0, head) + "\u2026" + text.slice(text.length - tail);
  }

  function isSubseqScore(needle, hay) {
    var ni = 0;
    var nl = needle.length;
    var hl = hay.length;
    if (nl === 0 || nl > hl) return -1;
    var first = -1;
    var prev = -1;
    var gaps = 0;
    for (var hi = 0; hi < hl && ni < nl; hi++) {
      if (hay.charCodeAt(hi) === needle.charCodeAt(ni)) {
        if (first === -1) first = hi;
        if (prev !== -1 && hi > prev + 1) gaps += hi - prev - 1;
        prev = hi;
        ni++;
      }
    }
    if (ni !== nl) return -1;
    return 140 - Math.min(80, gaps) - Math.min(30, first);
  }

  function isBoundary(str, idx) {
    if (idx <= 0) return true;
    var ch = str.charCodeAt(idx - 1);
    return ch === 47 || ch === 92 || ch === 95 || ch === 45 || ch === 32 || ch === 46;
  }

  function scoreItem(it, ql, tokens) {
    var ll = it.ll;
    var sl = it.sl;
    var base = 0;

    if (tokens.length === 1) {
      if (ll === ql) {
        base = 1000;
      } else {
        var li = ll.indexOf(ql);
        if (li === 0) {
          base = 760 - Math.min(40, ll.length - ql.length);
        } else if (li > 0) {
          base = (isBoundary(ll, li) ? 620 : 520) - Math.min(40, li);
        } else {
          var si = sl.indexOf(ql);
          if (si === 0) {
            base = 380;
          } else if (si > 0) {
            base = isBoundary(sl, si) ? 330 : 280;
          } else if (ql.length >= 2) {
            var sq = isSubseqScore(ql, ll);
            if (sq >= 0) {
              base = sq;
            } else {
              var sqs = isSubseqScore(ql, sl);
              if (sqs >= 0) base = Math.floor(sqs * 0.6);
            }
          }
        }
      }
    } else {
      var labelHits = 0;
      for (var t = 0; t < tokens.length; t++) {
        var tok = tokens[t];
        var inL = ll.indexOf(tok) !== -1;
        if (inL) {
          labelHits++;
        } else if (sl.indexOf(tok) === -1) {
          return -1;
        }
      }
      base = 420 + labelHits * 70;
      if (ll.indexOf(tokens[0]) === 0) base += 60;
    }

    if (base <= 0) return -1;
    return base + (KIND_BONUS[it.kind] || 0);
  }

  function findMatches(query) {
    if (!items || items.length === 0) return [];
    var trimmed = query.trim();
    if (!trimmed) {
      return items.slice(0, MAX_MATCHES);
    }
    var ql = trimmed.toLowerCase();
    var tokens = ql.split(/\s+/).filter(Boolean);
    if (tokens.length === 0) {
      return items.slice(0, MAX_MATCHES);
    }

    var top = [];
    var minScore = -1;

    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      var sc = scoreItem(it, ql, tokens);
      if (sc < 0) continue;
      if (top.length < MAX_MATCHES) {
        top.push({ score: sc, idx: i, item: it });
        if (top.length === MAX_MATCHES) {
          top.sort(function (a, b) { return (b.score - a.score) || (a.idx - b.idx); });
          minScore = top[MAX_MATCHES - 1].score;
        }
      } else if (sc > minScore) {
        top[MAX_MATCHES - 1] = { score: sc, idx: i, item: it };
        for (var k = MAX_MATCHES - 1; k > 0; k--) {
          if (
            top[k].score > top[k - 1].score ||
            (top[k].score === top[k - 1].score && top[k].idx < top[k - 1].idx)
          ) {
            var tmp = top[k - 1];
            top[k - 1] = top[k];
            top[k] = tmp;
          } else {
            break;
          }
        }
        minScore = top[MAX_MATCHES - 1].score;
      }
    }

    if (top.length < MAX_MATCHES) {
      top.sort(function (a, b) { return (b.score - a.score) || (a.idx - b.idx); });
    }
    return top.map(function (entry) { return entry.item; });
  }

  function fillRow(li, badgeText, labelText, subText) {
    li.textContent = "";

    var badge = document.createElement("span");
    badge.className = "tag";
    badge.style.flex = "none";
    badge.style.minWidth = "64px";
    badge.style.justifyContent = "center";
    badge.textContent = badgeText;

    var main = document.createElement("span");
    main.style.flex = "1 1 auto";
    main.style.minWidth = "0";
    main.style.overflow = "hidden";
    main.style.textOverflow = "ellipsis";
    main.style.whiteSpace = "nowrap";
    main.style.fontWeight = "500";
    main.textContent = labelText;

    li.appendChild(badge);
    li.appendChild(main);

    if (subText) {
      var sub = document.createElement("span");
      sub.className = "muted small";
      sub.style.flex = "0 1 42%";
      sub.style.minWidth = "0";
      sub.style.overflow = "hidden";
      sub.style.textOverflow = "ellipsis";
      sub.style.whiteSpace = "nowrap";
      sub.style.textAlign = "right";
      sub.textContent = subText;
      li.appendChild(sub);
    }
  }

  function applyActive() {
    for (var i = 0; i < 11; i++) {
      var isOn = i === activeIdx;
      rowEls[i].classList.toggle("active", isOn);
      rowEls[i].setAttribute("aria-selected", isOn ? "true" : "false");
    }
  }

  function render() {
    var raw = input.value;
    var trimmed = raw.trim();
    var matches = findMatches(raw);
    selectable = [];

    for (var i = 0; i < MAX_MATCHES; i++) {
      var li = rowEls[i];
      if (i < matches.length) {
        var m = matches[i];
        var label = m.kind === "file" ? midEllipsis(m.label, 52) : m.label;
        var badge = KIND_LABELS[m.kind] || m.kind || "Item";
        fillRow(li, badge, label, m.sub);
        rowUrls[i] = m.url;
        selectable.push(i);
      } else {
        li.textContent = "";
        rowUrls[i] = null;
      }
    }

    var actionLi = rowEls[ACTION_IDX];
    if (trimmed && DRIVE_OR_UNC_RE.test(trimmed)) {
      fillRow(actionLi, "Scan", "Scan folder '" + trimmed + "'", "Enter");
      rowUrls[ACTION_IDX] = "/scan?path=" + encodeURIComponent(trimmed);
    } else if (trimmed) {
      fillRow(actionLi, "Search", "Search all code for '" + trimmed + "'", "Enter");
      rowUrls[ACTION_IDX] = "/search?q=" + encodeURIComponent(trimmed) + "&scope=all";
    } else {
      fillRow(actionLi, "Search", "Search all code\u2026", "Enter");
      rowUrls[ACTION_IDX] = "/search";
    }
    selectable.push(ACTION_IDX);

    activeIdx = selectable[0];
    applyActive();
  }

  async function ensureLoaded() {
    if (items !== null || loading) return;
    loading = true;
    var data = null;
    try {
      if (window.cs && typeof window.cs.get === "function") {
        data = await window.cs.get("/api/palette");
      }
    } catch (e) {
      data = null;
    }
    loading = false;
    if (!data || !Array.isArray(data.items)) {
      return;
    }
    var parsed = [];
    for (var i = 0; i < data.items.length; i++) {
      var row = data.items[i];
      if (!Array.isArray(row) || row.length < 4) continue;
      var url = String(row[3] || "");
      if (!safeUrl(url)) continue;
      var kind = String(row[0] || "");
      var label = String(row[1] || "");
      var sub = String(row[2] || "");
      parsed.push({
        kind: kind,
        label: label,
        sub: sub,
        url: url,
        ll: label.toLowerCase(),
        sl: sub.toLowerCase()
      });
    }
    items = parsed;
    if (!overlay.hidden) {
      render();
    }
  }

  function openPalette(trigger) {
    openerEl = trigger || document.activeElement;
    overlay.hidden = false;
    input.value = "";
    render();
    input.focus();
    ensureLoaded();
  }

  function closePalette() {
    if (overlay.hidden) return;
    overlay.hidden = true;
    if (openerEl && typeof openerEl.focus === "function" && document.contains(openerEl)) {
      openerEl.focus();
    }
  }

  function goIdx(idx) {
    var url = rowUrls[idx];
    if (!safeUrl(url)) return;
    closePalette();
    window.location.href = url;
  }

  function moveSelection(delta) {
    if (selectable.length === 0) return;
    var pos = selectable.indexOf(activeIdx);
    if (pos === -1) pos = 0;
    pos = (pos + delta + selectable.length) % selectable.length;
    activeIdx = selectable[pos];
    applyActive();
  }

  document.addEventListener("keydown", function (e) {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === "k" || e.key === "K")) {
      e.preventDefault();
      if (overlay.hidden) {
        openPalette(document.querySelector("[data-palette-open]"));
      } else {
        closePalette();
      }
      return;
    }
    if (overlay.hidden) return;
    if (e.key === "Escape") {
      e.preventDefault();
      closePalette();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      moveSelection(1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      moveSelection(-1);
    } else if (e.key === "Enter") {
      e.preventDefault();
      goIdx(activeIdx);
    }
  });

  document.addEventListener("click", function (e) {
    var target = e.target;
    if (!target || !target.closest) return;
    var openBtn = target.closest("[data-palette-open]");
    if (openBtn) {
      e.preventDefault();
      openPalette(openBtn);
      return;
    }
    if (overlay.hidden) return;
    if (target === overlay) {
      closePalette();
      return;
    }
    var row = target.closest("li.palette-row");
    if (row && rowsList.contains(row)) {
      var idx = parseInt(row.getAttribute("data-idx") || "", 10);
      if (idx >= 0 && idx < 11 && rowUrls[idx]) {
        e.preventDefault();
        goIdx(idx);
      }
    }
  });

  rowsList.addEventListener("mousemove", function (e) {
    var row = e.target && e.target.closest ? e.target.closest("li.palette-row") : null;
    if (!row || !rowsList.contains(row)) return;
    var idx = parseInt(row.getAttribute("data-idx") || "", 10);
    if (idx >= 0 && idx < 11 && rowUrls[idx] && idx !== activeIdx) {
      activeIdx = idx;
      applyActive();
    }
  });

  input.addEventListener("input", function () {
    render();
  });
})();
