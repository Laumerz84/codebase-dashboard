"""Codebase import graph page with folder grouping and bundled edges."""
from __future__ import annotations

from pathlib import Path

from codestats import store, ui

CSS = """
.graph-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 320px;
  gap: 12px;
  align-items: start;
}
.graph-main {
  padding: 14px 16px;
}
.graph-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  height: 28px;
  margin-bottom: 10px;
  flex: none;
  min-width: 0;
  overflow: hidden;
}
.graph-note {
  flex: 1 1 auto;
  min-width: 0;
  font-size: 12px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.graph-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex: none;
}
#graph-toggle-all {
  width: 96px;
  min-width: 96px;
  max-width: 96px;
  justify-content: center;
  flex: none;
}
#graph-toggle-all.is-off {
  visibility: hidden;
  pointer-events: none;
}
.graph-legend {
  display: flex;
  align-items: center;
  gap: 10px;
  flex: none;
  font-size: 11.5px;
  color: var(--muted);
  white-space: nowrap;
}
.graph-leg-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.graph-leg-pkg {
  width: 12px;
  height: 8px;
  border-radius: 3px;
  border: 1.5px solid var(--accent);
  background: var(--soft);
  flex: none;
}
.graph-leg-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--accent);
  flex: none;
}
.graph-leg-line {
  width: 14px;
  height: 2px;
  border-radius: 1px;
  background: var(--muted);
  flex: none;
}
.graph-leg-line.loop {
  background: var(--red);
}
.graph-canvas-wrap {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  background: var(--soft);
  border: 1px solid var(--line);
  border-radius: 10px;
  overflow: hidden;
}
.graph-canvas {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  display: block;
}
.graph-empty {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  text-align: center;
  font-size: 13px;
  pointer-events: none;
}
.graph-empty[hidden] {
  display: none;
}
.graph-side {
  height: 580px;
  padding: 14px 16px;
  overflow: hidden;
}
.graph-side > .card-body {
  overflow: hidden;
}
.graph-side-inner {
  display: flex;
  flex-direction: column;
  gap: 8px;
  height: 100%;
  min-height: 0;
  overflow: hidden;
}
.g-panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 28px;
  flex: none;
  min-width: 0;
}
.g-panel-title {
  font-weight: 600;
  font-size: 13.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.g-panel-title.mono {
  font-family: var(--mono);
  font-size: 12.5px;
}
.g-panel-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  color: var(--muted);
  flex: none;
  min-width: 0;
}
.g-panel-meta-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
  font-variant-numeric: tabular-nums;
}
.g-panel-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: none;
}
.g-sec {
  flex: 1 1 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  border-top: 1px solid var(--line);
  padding-top: 7px;
}
.g-sec-head {
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--muted);
  margin-bottom: 5px;
  flex: none;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.g-list {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-right: 2px;
}
.g-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  min-height: 27px;
  padding: 3px 7px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--fg);
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
  flex: none;
  min-width: 0;
}
.g-row:hover {
  background: var(--soft);
  color: var(--accent);
}
.g-row.g-row-static {
  cursor: default;
}
.g-row.g-row-static:hover {
  background: transparent;
  color: var(--fg);
}
.g-row-name {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--mono);
  font-size: 12px;
}
.g-row-meta {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex: none;
  font-size: 11.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.g-empty {
  color: var(--muted);
  font-size: 12px;
  padding: 6px 2px;
}
@media (max-width: 760px) {
  .graph-layout {
    grid-template-columns: minmax(0, 1fr);
  }
  .graph-main {
    padding: 12px;
  }
  .graph-canvas-wrap {
    aspect-ratio: 4 / 5;
  }
  .graph-side {
    height: 440px;
    padding: 12px;
  }
  .graph-legend {
    display: none;
  }
}
"""


def _is_scanned(cid: str) -> bool:
    card = store.load_json(cid, "card")
    if isinstance(card, dict) and card.get("scanned_ts") is not None:
        return True
    return store.load_scan(cid) is not None


def _codebase_name(cid: str) -> str:
    card = store.load_json(cid, "card")
    if isinstance(card, dict) and card.get("name"):
        return str(card["name"])
    root = store.root_for(cid) or ""
    return (Path(root).name if root else "") or cid


def render(cid: str) -> str:
    """Render the import graph page for a codebase."""
    scanned = _is_scanned(cid)
    imp = store.load_analysis(cid, "imports") if scanned else None
    has_edges = bool(isinstance(imp, dict) and imp.get("edges"))

    if not scanned:
        empty_text = "Not scanned yet."
        empty_hidden = ""
    elif not has_edges:
        empty_text = "No imports between files found."
        empty_hidden = ""
    else:
        empty_text = ""
        empty_hidden = " hidden"

    canvas_card = (
        f'<section class="card graph-main">'
        f'<div class="graph-bar">'
        f'<div id="graph-note" class="graph-note">&nbsp;</div>'
        f'<div class="graph-controls">'
        f'<button id="graph-toggle-all" type="button" class="chip sm is-off">Expand all</button>'
        f'<div class="graph-legend" aria-hidden="true">'
        f'<span class="graph-leg-item"><span class="graph-leg-pkg"></span>Folder</span>'
        f'<span class="graph-leg-item"><span class="graph-leg-dot"></span>File</span>'
        f'<span class="graph-leg-item"><span class="graph-leg-line"></span>Bundled import</span>'
        f'<span class="graph-leg-item"><span class="graph-leg-line loop"></span>Loop</span>'
        f'</div>'
        f'</div>'
        f'</div>'
        f'<div id="graph-canvas-wrap" class="graph-canvas-wrap">'
        f'<canvas id="graph-canvas" class="graph-canvas"></canvas>'
        f'<div id="graph-empty" class="graph-empty muted"{empty_hidden}>{ui.esc(empty_text)}</div>'
        f'</div>'
        f'</section>'
    )

    side_card = (
        f'<section class="card graph-side">'
        f'<div class="card-body">'
        f'<div id="graph-side" class="graph-side-inner"></div>'
        f'</div>'
        f'</section>'
    )

    body = (
        f'{ui.page_head(cid, "graph")}'
        f'<div id="graph-root" class="graph-layout" data-cid="{ui.esc(cid)}" data-scanned="{"1" if scanned else "0"}">'
        f'{canvas_card}'
        f'{side_card}'
        f'</div>'
    )

    name = _codebase_name(cid)
    return ui.shell(f"{name} · Graph", body, active_id=cid, extra_css=CSS, scripts=("graph.js",))
