"""Codebase Map page (/c/<cid>/map) — interactive squarified treemap (PAGES 5, R52)."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from codestats import store, ui

_MODES: tuple[tuple[str, str], ...] = (
    ("heat", "Heat"),
    ("age", "Age"),
    ("tangle", "Tangle"),
    ("who", "Who"),
    ("language", "Language"),
    ("duplicates", "Duplicates"),
    ("todos", "TODOs"),
    ("dirty", "Not committed"),
)

CSS = """
.map-root{display:flex;flex-direction:column;gap:12px;min-width:0}
.map-toolbar{padding:10px 14px;gap:8px;overflow:hidden}
.map-modes-row{display:flex;align-items:center;gap:8px;height:32px;min-width:0}
.map-modes-lbl{font-size:12px;font-weight:600;color:var(--muted);flex:none;white-space:nowrap}
.map-modes{display:flex;align-items:center;gap:4px;flex:1 1 auto;min-width:0;overflow-x:auto;overflow-y:hidden;scrollbar-width:none}
.map-modes::-webkit-scrollbar{display:none}
.map-mode-btn{height:26px;padding:0 9px;border-radius:7px;border:1px solid var(--line);background:var(--soft);color:var(--fg);font-size:12px;font-weight:500;cursor:pointer;white-space:nowrap;flex:none}
.map-mode-btn:hover{border-color:var(--accent);color:var(--accent)}
.map-mode-btn.on{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600}
.map-tl-link{flex:none}
.map-legend{display:flex;align-items:center;gap:12px;height:24px;overflow-x:auto;overflow-y:hidden;white-space:nowrap;font-size:12px;scrollbar-width:none;min-width:0}
.map-legend::-webkit-scrollbar{display:none}
.map-lg-lbl{flex:none}
.map-lg-item{display:inline-flex;align-items:center;gap:5px;flex:none;color:var(--fg)}
.map-lg-sw{display:inline-block;width:11px;height:11px;border-radius:3px;border:1px solid rgba(128,128,128,.25);flex:none}
.map-layout{display:grid;grid-template-columns:minmax(0,1fr) 310px;gap:12px;align-items:start;min-width:0}
.map-canvas-card{padding:12px 14px;gap:8px;min-width:0;overflow:hidden}
.map-crumbs{display:flex;align-items:center;gap:6px;height:28px;overflow-x:auto;overflow-y:hidden;white-space:nowrap;scrollbar-width:none;min-width:0;font-size:12.5px}
.map-crumbs::-webkit-scrollbar{display:none}
.map-crumb-cur{font-weight:600;color:var(--fg);flex:none}
.map-crumb-hint{margin-left:auto;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.map-crumb-link{border:0;background:transparent;padding:0 2px;color:var(--accent);cursor:pointer;font-weight:500;flex:none}
.map-crumb-link:hover{text-decoration:underline}
.map-crumb-sep{flex:none}
.map-up-btn{margin-right:4px}
.map-stage{position:relative;width:100%;aspect-ratio:16 / 9;background:var(--soft);border:1px solid var(--line);border-radius:10px;overflow:hidden}
.map-canvas{position:absolute;inset:0;width:100%;height:100%;display:block;cursor:pointer}
.map-empty{position:absolute;inset:0;display:grid;place-items:center;text-align:center;padding:16px;font-size:13px}
.map-empty[hidden]{display:none}
.map-hover-bar{height:22px;line-height:22px;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.map-detail{height:540px;padding:14px 16px;overflow:hidden;min-width:0}
.map-detail .ct{height:22px;align-items:center}
.map-detail .ct-title{flex:1 1 0;min-width:0}
.map-detail .tag{flex:0 0 88px;width:88px;height:20px;justify-content:center;overflow:hidden;text-overflow:ellipsis}
.map-det-path{height:22px;line-height:22px;font-size:12.5px;color:var(--fg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-bottom:8px;flex:none}
.map-det-dl{margin:0;display:flex;flex-direction:column;gap:0;flex:1 1 auto;min-height:0;overflow:hidden}
.map-det-row{display:grid;grid-template-columns:108px minmax(0,1fr);align-items:center;gap:8px;height:36px;border-top:1px solid var(--line);min-width:0;flex:none}
.map-det-row dt{color:var(--muted);font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.map-det-row dd{margin:0;width:100%;height:24px;line-height:24px;font-size:12.5px;font-weight:600;color:var(--fg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0;text-align:right;font-variant-numeric:tabular-nums}
.map-det-row .who{max-width:100%;height:20px;line-height:18px;vertical-align:middle}
.map-det-actions{margin-top:auto;padding-top:12px;border-top:1px solid var(--line);display:flex;flex-direction:column;gap:8px;flex:none}
.map-det-link{width:100%}
.map-det-link.disabled{opacity:.42;pointer-events:none}
.map-detail .open-btns{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;width:100%}
.map-detail .open-btn{width:100%;padding:0 8px}
@media (max-width:760px){
  .map-layout{grid-template-columns:minmax(0,1fr)}
  .map-stage{aspect-ratio:4 / 5}
  .map-crumb-hint{display:none}
  .map-detail{height:480px}
  .map-detail .open-btn span{display:inline}
}
"""


def _mid_ellipsis(text: str, max_len: int = 38) -> str:
    s = str(text or "")
    if len(s) <= max_len:
        return s
    head = max(6, int((max_len - 1) * 0.4))
    tail = max(6, (max_len - 1) - head)
    return f"{s[:head]}…{s[-tail:]}"


def _initial_totals(core: dict | None, name: str) -> dict[str, str]:
    if not isinstance(core, dict) or not isinstance(core.get("files"), list):
        return {
            "badge": "Not scanned",
            "path": name,
            "lines": "–",
            "changes": "–",
            "last": "–",
            "tangle": "–",
            "who": "–",
            "lang": "–",
            "flags": "–",
        }
    files = core["files"]
    loc = sum(int(r[2]) for r in files if isinstance(r, (list, tuple)) and len(r) >= 8)
    changes = sum(int(r[6]) for r in files if isinstance(r, (list, tuple)) and len(r) >= 8)
    todos = sum(int(r[7]) for r in files if isinstance(r, (list, tuple)) and len(r) >= 8)
    git_info = core.get("git") if isinstance(core.get("git"), dict) else {}
    last_ts = git_info.get("last_ts")
    dirty = int(git_info.get("dirty") or 0)
    flag_parts: list[str] = []
    if dirty > 0:
        flag_parts.append(f"{dirty} uncommitted")
    if todos > 0:
        flag_parts.append(f"{todos} TODOs")
    n_files = len(files)
    return {
        "badge": f"{n_files:,} {'file' if n_files == 1 else 'files'}",
        "path": name,
        "lines": f"{loc:,}",
        "changes": f"{changes:,}",
        "last": ui.rel_time(last_ts),
        "tangle": "–",
        "who": "–",
        "lang": f"{n_files:,} code files",
        "flags": " · ".join(flag_parts) if flag_parts else "Clean",
    }


def render(cid: str) -> str:
    core = store.load_scan(cid)
    card = store.load_json(cid, "card") or {}
    root = str((core or {}).get("root") or card.get("root") or store.root_for(cid) or "")
    name = str((core or {}).get("name") or card.get("name") or (Path(root).name if root else "") or cid)
    scanned = isinstance(core, dict) and isinstance(core.get("files"), list)
    cid_q = quote(str(cid), safe="")
    e = ui.esc

    mode_buttons = "".join(
        f'<button type="button" class="map-mode-btn{" on" if i == 0 else ""}" '
        f'data-map-mode="{key}" aria-pressed="{"true" if i == 0 else "false"}">{e(label)}</button>'
        for i, (key, label) in enumerate(_MODES)
    )

    init_legend = (
        '<span class="map-lg-lbl muted">Changes in 90 days:</span>'
        '<span class="map-lg-item"><i class="map-lg-sw heat-0"></i><span>0</span></span>'
        '<span class="map-lg-item"><i class="map-lg-sw heat-1"></i><span>Low</span></span>'
        '<span class="map-lg-item"><i class="map-lg-sw heat-2"></i><span>Moderate</span></span>'
        '<span class="map-lg-item"><i class="map-lg-sw heat-3"></i><span>Busy</span></span>'
        '<span class="map-lg-item"><i class="map-lg-sw heat-4"></i><span>High</span></span>'
    )

    toolbar = (
        f'<section class="card map-toolbar">'
        f'<div class="map-modes-row">'
        f'<span class="map-modes-lbl">Colour by</span>'
        f'<div class="map-modes" role="group" aria-label="Colour by">{mode_buttons}</div>'
        f'<a class="chip sm map-tl-link" href="/c/{cid_q}/timelapse">{ui.icon("play", 13)}<span>Time-lapse</span></a>'
        f'</div>'
        f'<div id="map-legend" class="map-legend">{init_legend}</div>'
        f'</section>'
    )

    if scanned:
        stage_inner = (
            '<canvas id="map-canvas" class="map-canvas" aria-label="Codebase map"></canvas>'
            '<div id="map-empty" class="map-empty muted" hidden>No code files in the last scan.</div>'
        )
        hover_text = "Click a folder to zoom in · click a file to select"
    else:
        stage_inner = '<div class="map-empty muted">Not scanned yet.</div>'
        hover_text = "Not scanned yet."

    canvas_card = (
        f'<section class="card map-canvas-card">'
        f'<div id="map-crumbs" class="map-crumbs">'
        f'<span class="map-crumb-cur">{e(name)}</span>'
        f'<span class="map-crumb-hint muted">Click a folder label to zoom in · click a file to inspect</span>'
        f'</div>'
        f'<div id="map-stage" class="map-stage">{stage_inner}</div>'
        f'<div id="map-hover" class="map-hover-bar muted">{e(hover_text)}</div>'
        f'</section>'
    )

    tot = _initial_totals(core, name)
    page_link_cls = "btn sm map-det-link" if scanned else "btn sm map-det-link disabled"
    page_link_aria = "" if scanned else ' aria-disabled="true" tabindex="-1"'

    detail_card = (
        f'<aside class="card map-detail">'
        f'<div class="ct">'
        f'<span id="map-det-kind" class="ct-title">Codebase totals</span>'
        f'<span id="map-det-badge" class="tag">{e(tot["badge"])}</span>'
        f'</div>'
        f'<div id="map-det-path" class="map-det-path mono" title="{e(tot["path"])}">{e(_mid_ellipsis(tot["path"]))}</div>'
        f'<dl class="map-det-dl">'
        f'<div class="map-det-row"><dt>Lines of code</dt><dd id="map-d-lines">{e(tot["lines"])}</dd></div>'
        f'<div class="map-det-row"><dt>Changes (90 d)</dt><dd id="map-d-changes">{e(tot["changes"])}</dd></div>'
        f'<div class="map-det-row"><dt>Last changed</dt><dd id="map-d-last">{e(tot["last"])}</dd></div>'
        f'<div class="map-det-row"><dt>Top tangle</dt><dd id="map-d-tangle">{e(tot["tangle"])}</dd></div>'
        f'<div class="map-det-row"><dt>Who</dt><dd id="map-d-who">{e(tot["who"])}</dd></div>'
        f'<div class="map-det-row"><dt>Scope</dt><dd id="map-d-lang">{e(tot["lang"])}</dd></div>'
        f'<div class="map-det-row"><dt>Notes</dt><dd id="map-d-flags">{e(tot["flags"])}</dd></div>'
        f'</dl>'
        f'<div class="map-det-actions">'
        f'<a id="map-det-page" class="{page_link_cls}" href="/c/{cid_q}/folders"{page_link_aria}>Open folders</a>'
        f'<div id="map-det-open">{ui.open_buttons(cid)}</div>'
        f'</div>'
        f'</aside>'
    )

    body = (
        ui.page_head(cid, "map")
        + f'<div id="map-root" class="map-root" data-cid="{e(cid)}" data-name="{e(name)}" data-scanned="{"1" if scanned else "0"}">'
        + toolbar
        + f'<div class="map-layout">{canvas_card}{detail_card}</div>'
        + '</div>'
    )
    return ui.shell(
        f"{name} · Map",
        body,
        active_id=cid,
        extra_css=CSS,
        scripts=("treemap.js", "map.js"),
    )
