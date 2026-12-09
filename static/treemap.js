/* Squarified hierarchical treemap layout and canvas renderer (PAGES 5, 6, R52).
 *
 * Shared contract (R52):
 *   Treemap.layout(items, width, height) -> rects
 *     - items: [{id, value, children?}, ...]; folder value = sum of children
 *     - rects: flat array of {id, x, y, w, h, value, isGroup, depth} in CSS px,
 *       with each group emitted before its children
 *   Treemap.draw(canvas, rects, colourOf, labelOf, opts)
 *     - clears canvas, handles devicePixelRatio
 *     - colourOf(rect) -> CSS colour string or null (null = skip)
 *     - labelOf(rect) -> string or null (null = skip)
 *     - opts: {scaleOf?(rect) -> 0..1 (default 1), hoverId?, selectedId?}
 */
(function () {
  "use strict";

  function prepareNodes(items) {
    if (!Array.isArray(items) || !items.length) return [];
    var out = [];
    for (var i = 0; i < items.length; i++) {
      var raw = items[i];
      if (!raw || raw.id == null) continue;
      if (Array.isArray(raw.children)) {
        var kids = prepareNodes(raw.children);
        var sum = 0;
        for (var j = 0; j < kids.length; j++) sum += kids[j].value;
        if (sum > 0) {
          out.push({ id: String(raw.id), value: sum, isGroup: true, children: kids });
        }
      } else {
        var v = Number(raw.value);
        if (Number.isFinite(v) && v > 0) {
          out.push({ id: String(raw.id), value: v, isGroup: false, children: null });
        }
      }
    }
    out.sort(function (a, b) {
      if (b.value !== a.value) return b.value - a.value;
      return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
    });
    return out;
  }

  function worstAspect(row, side, scale) {
    if (!row.length || side <= 0) return Infinity;
    var sum = 0;
    var maxA = 0;
    var minA = Infinity;
    for (var i = 0; i < row.length; i++) {
      var a = row[i].value * scale;
      sum += a;
      if (a > maxA) maxA = a;
      if (a < minA) minA = a;
    }
    if (sum <= 0 || minA <= 0) return Infinity;
    var s2 = side * side;
    var sum2 = sum * sum;
    return Math.max((s2 * maxA) / sum2, sum2 / (s2 * minA));
  }

  function squarifyInto(nodes, x, y, w, h, depth, out) {
    if (!nodes.length || w <= 0 || h <= 0) return;

    var remTotal = 0;
    for (var i = 0; i < nodes.length; i++) remTotal += nodes[i].value;
    if (remTotal <= 0) return;

    var rx = x;
    var ry = y;
    var rw = w;
    var rh = h;
    var idx = 0;
    var placed = [];

    while (idx < nodes.length && rw > 0 && rh > 0 && remTotal > 0) {
      var shortSide = Math.min(rw, rh);
      var areaScale = (rw * rh) / remTotal;
      var row = [nodes[idx]];
      var rowVal = nodes[idx].value;
      idx += 1;

      var curWorst = worstAspect(row, shortSide, areaScale);
      while (idx < nodes.length) {
        row.push(nodes[idx]);
        var nextWorst = worstAspect(row, shortSide, areaScale);
        if (nextWorst <= curWorst) {
          rowVal += nodes[idx].value;
          curWorst = nextWorst;
          idx += 1;
        } else {
          row.pop();
          break;
        }
      }

      var rowArea = rowVal * areaScale;
      if (rw >= rh) {
        var stripW = rh > 0 ? Math.min(rw, rowArea / rh) : 0;
        var cy = ry;
        for (var k = 0; k < row.length; k++) {
          var item = row[k];
          var ih = (k === row.length - 1)
            ? Math.max(0, ry + rh - cy)
            : (rowVal > 0 ? (item.value / rowVal) * rh : 0);
          placed.push({ node: item, x: rx, y: cy, w: stripW, h: ih });
          cy += ih;
        }
        rx += stripW;
        rw = Math.max(0, rw - stripW);
      } else {
        var stripH = rw > 0 ? Math.min(rh, rowArea / rw) : 0;
        var cx = rx;
        for (var m = 0; m < row.length; m++) {
          var item2 = row[m];
          var iw = (m === row.length - 1)
            ? Math.max(0, rx + rw - cx)
            : (rowVal > 0 ? (item2.value / rowVal) * rw : 0);
          placed.push({ node: item2, x: cx, y: ry, w: iw, h: stripH });
          cx += iw;
        }
        ry += stripH;
        rh = Math.max(0, rh - stripH);
      }
      remTotal -= rowVal;
    }

    for (var p = 0; p < placed.length; p++) {
      var entry = placed[p];
      var nd = entry.node;
      var rect = {
        id: nd.id,
        x: entry.x,
        y: entry.y,
        w: entry.w,
        h: entry.h,
        value: nd.value,
        isGroup: nd.isGroup,
        depth: depth
      };
      out.push(rect);

      if (nd.isGroup && nd.children && nd.children.length) {
        var pad = (rect.w >= 28 && rect.h >= 28) ? 2 : (rect.w >= 10 && rect.h >= 10 ? 1 : 0);
        var header = (rect.w >= 48 && rect.h >= 34) ? 16 : 0;
        var innerX = rect.x + pad;
        var innerY = rect.y + pad + header;
        var innerW = rect.w - pad * 2;
        var innerH = rect.h - pad * 2 - header;
        if (innerW > 0.5 && innerH > 0.5) {
          squarifyInto(nd.children, innerX, innerY, innerW, innerH, depth + 1, out);
        }
      }
    }
  }

  function layout(items, width, height) {
    var w = Number(width);
    var h = Number(height);
    if (!Number.isFinite(w) || !Number.isFinite(h) || w <= 0 || h <= 0) return [];
    var prepared = prepareNodes(items);
    if (!prepared.length) return [];
    var rects = [];
    squarifyInto(prepared, 0, 0, w, h, 0, rects);
    return rects;
  }

  function readThemeTokens() {
    var cs = getComputedStyle(document.documentElement);
    function tok(name, fallback) {
      var v = cs.getPropertyValue(name);
      return v ? v.trim() : fallback;
    }
    return {
      bg: tok("--bg", "#f4f6fa"),
      card: tok("--card", "#ffffff"),
      soft: tok("--soft", "#f1f4f9"),
      line: tok("--line", "#e7eaf0"),
      fg: tok("--fg", "#0f172a"),
      muted: tok("--muted", "#6b7280"),
      accent: tok("--accent", "#3366ff"),
      font: tok("--font", '"Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif')
    };
  }

  var lumCache = {};
  var probeCtx = null;

  function contrastText(fillColor, darkText, lightText) {
    if (!fillColor || typeof fillColor !== "string") return darkText;
    var cached = lumCache[fillColor];
    if (cached !== undefined) return cached > 0.52 ? darkText : lightText;

    var r = -1;
    var g = 0;
    var b = 0;
    var c = fillColor.trim();
    if (c.charAt(0) === "#") {
      var hex = c.slice(1);
      if (hex.length === 3) {
        r = parseInt(hex[0] + hex[0], 16);
        g = parseInt(hex[1] + hex[1], 16);
        b = parseInt(hex[2] + hex[2], 16);
      } else if (hex.length === 6) {
        r = parseInt(hex.slice(0, 2), 16);
        g = parseInt(hex.slice(2, 4), 16);
        b = parseInt(hex.slice(4, 6), 16);
      }
    } else if (c.indexOf("rgb") === 0) {
      var m = c.match(/[\d.]+/g);
      if (m && m.length >= 3) {
        r = Number(m[0]);
        g = Number(m[1]);
        b = Number(m[2]);
      }
    } else {
      try {
        if (!probeCtx) {
          var pCanvas = document.createElement("canvas");
          pCanvas.width = 1;
          pCanvas.height = 1;
          probeCtx = pCanvas.getContext("2d");
        }
        if (probeCtx) {
          probeCtx.clearRect(0, 0, 1, 1);
          probeCtx.fillStyle = c;
          probeCtx.fillRect(0, 0, 1, 1);
          var px = probeCtx.getImageData(0, 0, 1, 1).data;
          r = px[0];
          g = px[1];
          b = px[2];
        }
      } catch (e) {
        r = -1;
      }
    }
    if (r < 0 || !Number.isFinite(r)) return darkText;
    var lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
    lumCache[fillColor] = lum;
    return lum > 0.52 ? darkText : lightText;
  }

  function fitText(ctx, text, maxW) {
    if (!text || maxW <= 4) return "";
    if (ctx.measureText(text).width <= maxW) return text;
    var ell = "\u2026";
    var ellW = ctx.measureText(ell).width;
    if (ellW > maxW) return "";
    var lo = 0;
    var hi = text.length;
    while (lo < hi) {
      var mid = (lo + hi + 1) >> 1;
      if (ctx.measureText(text.slice(0, mid)).width + ellW <= maxW) {
        lo = mid;
      } else {
        hi = mid - 1;
      }
    }
    return lo > 0 ? text.slice(0, lo) + ell : "";
  }

  function draw(canvas, rects, colourOf, labelOf, opts) {
    if (!canvas || !canvas.getContext) return;
    var cssW = canvas.clientWidth || 0;
    var cssH = canvas.clientHeight || 0;
    if ((!cssW || !cssH) && canvas.getBoundingClientRect) {
      var box = canvas.getBoundingClientRect();
      cssW = box.width || 0;
      cssH = box.height || 0;
    }
    if (cssW <= 0 || cssH <= 0) return;

    var dpr = Math.max(1, Math.min(3, window.devicePixelRatio || 1));
    var bw = Math.max(1, Math.round(cssW * dpr));
    var bh = Math.max(1, Math.round(cssH * dpr));
    if (canvas.width !== bw) canvas.width = bw;
    if (canvas.height !== bh) canvas.height = bh;

    var ctx = canvas.getContext("2d");
    if (!ctx) return;

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    var theme = readThemeTokens();
    ctx.clearRect(0, 0, cssW, cssH);
    ctx.fillStyle = theme.soft;
    ctx.fillRect(0, 0, cssW, cssH);

    if (!Array.isArray(rects) || !rects.length) return;

    var options = opts && typeof opts === "object" ? opts : {};
    var scaleOf = typeof options.scaleOf === "function" ? options.scaleOf : null;
    var hoverId = options.hoverId != null ? String(options.hoverId) : null;
    var selectedId = options.selectedId != null ? String(options.selectedId) : null;
    var hoverRect = null;
    var selectedRect = null;

    var isDark = document.documentElement.getAttribute("data-theme") === "dark";
    var leafBorder = isDark ? "rgba(15, 18, 24, 0.55)" : "rgba(255, 255, 255, 0.72)";
    var groupBorder = theme.line;
    var darkInk = "#0f172a";
    var lightInk = "#f8fafc";

    ctx.textBaseline = "middle";

    for (var i = 0; i < rects.length; i++) {
      var r = rects[i];
      if (!r || r.w <= 0 || r.h <= 0) continue;

      if (r.isGroup) {
        var gc = typeof colourOf === "function" ? colourOf(r) : undefined;
        if (gc === null) continue;
        var gFill = (typeof gc === "string" && gc !== "") ? gc : theme.card;
        if (gFill !== "transparent") {
          ctx.fillStyle = gFill;
          ctx.fillRect(r.x, r.y, r.w, r.h);
        }
        if (r.w >= 3 && r.h >= 3) {
          ctx.strokeStyle = groupBorder;
          ctx.lineWidth = 1;
          ctx.strokeRect(r.x + 0.5, r.y + 0.5, Math.max(0, r.w - 1), Math.max(0, r.h - 1));
        }
        if (r.w >= 48 && r.h >= 34 && typeof labelOf === "function") {
          var glbl = labelOf(r);
          if (glbl !== null && glbl !== undefined && glbl !== "") {
            ctx.font = "600 11px " + theme.font;
            ctx.fillStyle = theme.muted;
            var gText = fitText(ctx, String(glbl), r.w - 10);
            if (gText) {
              ctx.fillText(gText, r.x + 5, r.y + 9);
            }
          }
        }
        if (hoverId !== null && r.id === hoverId) hoverRect = r;
        if (selectedId !== null && r.id === selectedId) selectedRect = r;
        continue;
      }

      var scale = 1;
      if (scaleOf) {
        scale = Number(scaleOf(r));
        if (!Number.isFinite(scale) || scale <= 0) continue;
        if (scale > 1) scale = 1;
      } else if (typeof r.fill === "number") {
        scale = r.fill;
        if (!Number.isFinite(scale) || scale <= 0) continue;
        if (scale > 1) scale = 1;
      }

      var col = typeof colourOf === "function" ? colourOf(r) : null;
      if (col === null || col === undefined || col === "") continue;

      var gap = (r.w >= 4 && r.h >= 4) ? 1 : 0;
      var rx = r.x + gap * 0.5;
      var ry = r.y + gap * 0.5;
      var rw = Math.max(0.5, r.w - gap);
      var rh = Math.max(0.5, r.h - gap);

      var dx = rx;
      var dy = ry;
      var dw = rw;
      var dh = rh;
      if (scale < 1) {
        var factor = Math.sqrt(scale);
        dw = Math.max(1, rw * factor);
        dh = Math.max(1, rh * factor);
        dx = rx + (rw - dw) * 0.5;
        dy = ry + (rh - dh) * 0.5;
      }

      ctx.fillStyle = col;
      ctx.fillRect(dx, dy, dw, dh);

      if (dw >= 3 && dh >= 3) {
        ctx.strokeStyle = leafBorder;
        ctx.lineWidth = 1;
        ctx.strokeRect(dx + 0.5, dy + 0.5, Math.max(0, dw - 1), Math.max(0, dh - 1));
      }

      if (dw >= 34 && dh >= 16 && typeof labelOf === "function") {
        var lbl = labelOf(r);
        if (lbl !== null && lbl !== undefined && lbl !== "") {
          ctx.font = "500 11px " + theme.font;
          ctx.fillStyle = contrastText(col, darkInk, lightInk);
          var text = fitText(ctx, String(lbl), dw - 8);
          if (text) {
            ctx.fillText(text, dx + 4, dy + Math.min(11, dh * 0.5));
          }
        }
      }

      if (hoverId !== null && r.id === hoverId) hoverRect = r;
      if (selectedId !== null && r.id === selectedId) selectedRect = r;
    }

    if (hoverRect && hoverRect !== selectedRect) {
      ctx.fillStyle = isDark ? "rgba(255, 255, 255, 0.10)" : "rgba(15, 23, 42, 0.08)";
      ctx.fillRect(hoverRect.x, hoverRect.y, hoverRect.w, hoverRect.h);
      ctx.strokeStyle = theme.fg;
      ctx.lineWidth = 1.5;
      ctx.strokeRect(hoverRect.x + 1, hoverRect.y + 1, Math.max(0, hoverRect.w - 2), Math.max(0, hoverRect.h - 2));
    }

    if (selectedRect) {
      ctx.strokeStyle = isDark ? "#ffffff" : "#0f172a";
      ctx.lineWidth = 3;
      ctx.strokeRect(
        selectedRect.x + 1.5,
        selectedRect.y + 1.5,
        Math.max(0, selectedRect.w - 3),
        Math.max(0, selectedRect.h - 3)
      );
      ctx.strokeStyle = theme.accent;
      ctx.lineWidth = 2;
      ctx.strokeRect(
        selectedRect.x + 1.5,
        selectedRect.y + 1.5,
        Math.max(0, selectedRect.w - 3),
        Math.max(0, selectedRect.h - 3)
      );
    }
  }

  function hitTest(rects, x, y) {
    if (!Array.isArray(rects) || !rects.length) return null;
    for (var i = rects.length - 1; i >= 0; i--) {
      var r = rects[i];
      if (!r || r.isGroup) continue;
      if (x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h) {
        return r;
      }
    }
    for (var j = rects.length - 1; j >= 0; j--) {
      var g = rects[j];
      if (!g || !g.isGroup) continue;
      if (x >= g.x && x <= g.x + g.w && y >= g.y && y <= g.y + g.h) {
        return g;
      }
    }
    return null;
  }

  window.Treemap = {
    layout: layout,
    draw: draw,
    hitTest: hitTest
  };
})();
