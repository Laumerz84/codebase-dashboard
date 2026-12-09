"""Codebase Time-lapse page (/c/<cid>/timelapse) (PAGES 6, R25, R26, R41, R49, R52, W30)."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from codestats import config, store, ui

_NUM_LANG_COLORS = 6

CSS = """
.tl-card {
  padding: 16px 18px;
}
.tl-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 40px;
  margin-bottom: 12px;
  min-width: 0;
  overflow: hidden;
}
.tl-btns {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: none;
}
.tl-play {
  width: 82px;
  justify-content: center;
}
.tl-play .tl-ic-pause {
  display: none;
}
.tl-play[data-playing="1"] .tl-ic-play {
  display: none;
}
.tl-play[data-playing="1"] .tl-ic-pause {
  display: inline-flex;
}
.tl-play .tl-ic-play {
  display: inline-flex;
}
.tl-speeds {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  flex: none;
}
.tl-speed {
  width: 34px;
  padding: 0;
  justify-content: center;
}
.tl-speed.on {
  background: var(--accent-soft);
  border-color: var(--accent);
  color: var(--accent);
  font-weight: 600;
}
.tl-slider-wrap {
  flex: 1 1 auto;
  min-width: 60px;
  display: flex;
  align-items: center;
}
.tl-slider {
  width: 100%;
  height: 24px;
  margin: 0;
  accent-color: var(--accent);
  cursor: pointer;
}
.tl-slider:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}
.tl-readout {
  width: 280px;
  flex: none;
  text-align: right;
  font-size: 12.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.tl-map-link {
  flex: none;
}
.tl-stage {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  background: var(--soft);
  border: 1px solid var(--line);
  border-radius: 10px;
  overflow: hidden;
}
.tl-canvas {
  display: block;
  width: 100%;
  height: 100%;
}
.tl-empty {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  text-align: center;
  padding: 16px;
  font-size: 13.5px;
  color: var(--muted);
  background: var(--soft);
}
.tl-empty[hidden] {
  display: none;
}
.tl-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  height: 24px;
  margin-top: 10px;
  font-size: 12px;
  color: var(--muted);
  overflow: hidden;
  min-width: 0;
}
.tl-legend {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  flex: 1 1 auto;
  overflow: hidden;
  white-space: nowrap;
}
.tl-leg-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex: none;
}
.tl-leg-dot {
  width: 8px;
  height: 8px;
  border-radius: 2px;
  background: var(--c, var(--lang-0));
  flex: none;
}
.tl-hover {
  flex: 0 1 auto;
  max-width: 48%;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-align: right;
  font-family: var(--mono);
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
}
@media (max-width: 960px) {
  .tl-bar {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-rows: 32px 24px 20px;
    gap: 6px 8px;
    height: 88px;
    align-items: center;
  }
  .tl-btns {
    grid-column: 1;
    grid-row: 1;
    min-width: 0;
  }
  .tl-map-link {
    grid-column: 2;
    grid-row: 1;
  }
  .tl-slider-wrap {
    grid-column: 1 / -1;
    grid-row: 2;
    min-width: 0;
  }
  .tl-readout {
    grid-column: 1 / -1;
    grid-row: 3;
    width: 100%;
    text-align: left;
    font-size: 12px;
  }
}
@media (max-width: 760px) {
  .tl-card {
    padding: 12px;
  }
  .tl-play {
    width: 74px;
  }
  .tl-speed {
    width: 30px;
  }
  .tl-stage {
    aspect-ratio: 4 / 5;
  }
  .tl-hover {
    display: none;
  }
}
""".strip()


def _fmt_date(ts: object) -> str:
    try:
        val = float(ts)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "–"
    if val <= 0:
        return "–"
    try:
        return datetime.fromtimestamp(val).strftime("%Y-%m-%d")
    except (OSError, OverflowError, ValueError):
        return "–"


def _build_lang_maps(core: dict | None) -> tuple[dict[str, int], dict[str, str], list[tuple[str, int]]]:
    """Assign each code language an index 0..5, prioritizing the codebase's largest languages."""
    ordered_langs: list[str] = []
    seen: set[str] = set()

    if isinstance(core, dict) and isinstance(core.get("langs"), dict):
        ranked = [
            (lang, int((info or {}).get("code") or 0))
            for lang, info in core["langs"].items()
            if lang not in config.NOT_CODE and isinstance(info, dict) and int(info.get("code") or 0) > 0
        ]
        ranked.sort(key=lambda item: (-item[1], item[0]))
        for lang, _ in ranked:
            if lang not in seen:
                ordered_langs.append(lang)
                seen.add(lang)

    legend = [(lang, idx % _NUM_LANG_COLORS) for idx, lang in enumerate(ordered_langs[:_NUM_LANG_COLORS])]

    all_code_langs = sorted({lang for _, (lang, _, _) in config.LANGS.items() if lang not in config.NOT_CODE})
    for lang in all_code_langs:
        if lang not in seen:
            ordered_langs.append(lang)
            seen.add(lang)

    lang_to_idx = {lang: idx % _NUM_LANG_COLORS for idx, lang in enumerate(ordered_langs)}
    ext_color: dict[str, int] = {}
    ext_lang: dict[str, str] = {}
    for ext, (lang, _, _) in config.LANGS.items():
        if lang in config.NOT_CODE:
            continue
        ext_color[ext.lower()] = lang_to_idx[lang]
        ext_lang[ext.lower()] = lang

    return ext_color, ext_lang, legend


def _codebase_name(cid: str, core: dict | None) -> str:
    if isinstance(core, dict) and core.get("name"):
        return str(core["name"])
    card_data = store.load_json(cid, "card")
    if isinstance(card_data, dict) and card_data.get("name"):
        return str(card_data["name"])
    root = store.root_for(cid) or ""
    return (Path(root).name if root else "") or cid


def _safe_json_script(obj: dict) -> str:
    return json.dumps(obj, separators=(",", ":")).replace("</", "<\\/")


def render(cid: str) -> str:
    core = store.load_scan(cid)
    tl_data = store.load_analysis(cid, "timelapse")
    frames = (tl_data.get("frames") if isinstance(tl_data, dict) else None) or []
    frames = [f for f in frames if isinstance(f, dict)]
    has_files = any(bool(f.get("set")) for f in frames)

    if core is None:
        state = "unscanned"
        empty_msg = "Not scanned yet."
    elif not frames or not has_files:
        state = "no_history"
        empty_msg = "Needs a git history."
    else:
        state = "ready"
        empty_msg = ""

    ready = state == "ready"
    if ready:
        last = frames[-1]
        date_str = _fmt_date(last.get("ts"))
        n = int(last.get("n") or len(frames))
        total_commits = n
        total_lines = int(last.get("total") or 0)
        readout_text = f"{date_str} · commit {n:,} of {total_commits:,} · {total_lines:,} lines"
        max_idx = max(0, len(frames) - 1)
        cur_idx = max_idx
    else:
        readout_text = "– · commit 0 of 0 · 0 lines"
        max_idx = 0
        cur_idx = 0

    dis = "" if ready else " disabled"
    empty_hidden = " hidden" if ready else ""

    ext_color, ext_lang, legend = _build_lang_maps(core)
    legend_html = "".join(
        f'<span class="tl-leg-item"><span class="tl-leg-dot lang-{idx}"></span><span>{ui.esc(lang)}</span></span>'
        for lang, idx in legend
    ) or '<span class="muted">Languages coloured by file extension</span>'
    hover_text = "Hover a file to inspect" if ready else "–"

    cfg_json = _safe_json_script({
        "cid": cid,
        "hasHistory": ready,
        "extColor": ext_color,
        "extLang": ext_lang,
    })

    cid_q = quote(str(cid), safe="")
    map_href = f"/c/{cid_q}/map"
    name = _codebase_name(cid, core)

    controls = (
        f'<div class="tl-bar">'
        f'<div class="tl-btns">'
        f'<button type="button" id="tl-play" class="btn sm tl-play" data-playing="0" aria-pressed="false"{dis}>'
        f'<span class="tl-ic-play">{ui.icon("play", 13)}</span>'
        f'<span class="tl-ic-pause">{ui.icon("pause", 13)}</span>'
        f'<span class="tl-play-lbl">Play</span>'
        f'</button>'
        f'<div class="tl-speeds" role="group" aria-label="Playback speed">'
        f'<button type="button" class="chip sm tl-speed on" data-tl-speed="1" aria-pressed="true"{dis}>1x</button>'
        f'<button type="button" class="chip sm tl-speed" data-tl-speed="2" aria-pressed="false"{dis}>2x</button>'
        f'<button type="button" class="chip sm tl-speed" data-tl-speed="4" aria-pressed="false"{dis}>4x</button>'
        f'</div>'
        f'</div>'
        f'<div class="tl-slider-wrap">'
        f'<input type="range" id="tl-slider" class="tl-slider" min="0" max="{max_idx}" value="{cur_idx}" '
        f'aria-label="Commit frame"{dis}>'
        f'</div>'
        f'<div id="tl-readout" class="tl-readout">{ui.esc(readout_text)}</div>'
        f'<a class="chip sm tl-map-link" href="{map_href}">{ui.icon("map", 13)}<span>Map</span></a>'
        f'</div>'
    )

    stage = (
        f'<div id="tl-stage" class="tl-stage">'
        f'<canvas id="tl-canvas" class="tl-canvas" aria-label="Codebase time-lapse treemap"></canvas>'
        f'<div id="tl-empty" class="tl-empty"{empty_hidden}>{ui.esc(empty_msg)}</div>'
        f'</div>'
    )

    foot = (
        f'<div class="tl-foot">'
        f'<div class="tl-legend">{legend_html}</div>'
        f'<div id="tl-hover" class="tl-hover">{ui.esc(hover_text)}</div>'
        f'</div>'
    )

    body = (
        ui.page_head(cid, "map")
        + f'<section id="tl-root" class="card tl-card" data-cid="{ui.esc(cid)}" data-has-history="{"1" if ready else "0"}">'
        + controls
        + stage
        + foot
        + f'<script type="application/json" id="tl-config">{cfg_json}</script>'
        + '</section>'
    )
    return ui.shell(
        f"{name} · Time-lapse",
        body,
        active_id=cid,
        extra_css=CSS,
        scripts=("treemap.js", "timelapse.js"),
    )
