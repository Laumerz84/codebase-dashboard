"""Codebase Trends page (/c/<cid>/trends?range=30|90|365|all) (PAGES 12, R23, R25, R53).

Counting & layout rules (R0b / W37-8, W37-9):
- Valid ranges are "30", "90", "365", "all"; blank or unknown values default to "90".
- Numeric ranges include saved scans with scan["at"] >= now - int(range) * 86400.
- Always renders the six 260 px metric cards (2 per row, 1 column <= 760 px) so geometry
  matches across populated, 1-scan, non-git, and never-scanned states (zero CLS).
"""
from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from codestats import charts_trend, store, ui

_RANGES: tuple[tuple[str, str], ...] = (
    ("30", "30 days"),
    ("90", "90 days"),
    ("365", "1 year"),
    ("all", "All"),
)
_VALID_RANGES = frozenset(k for k, _ in _RANGES)


def _fmt_int(v: float) -> str:
    return f"{int(round(v)):,}"


def _fmt_ratio(v: float) -> str:
    return f"{float(v):.2f}"


# (card title, history key, latest-value formatter, y-axis formatter, invert pill)
_METRICS: tuple[tuple[str, str, Callable[[float], str], Callable[[float], str], bool], ...] = (
    ("Lines of code", "loc", _fmt_int, ui.compact, False),
    ("Files", "files", _fmt_int, ui.compact, False),
    ("Disk size", "bytes", ui.fmt_bytes, ui.fmt_bytes, False),
    ("TODOs", "todos", _fmt_int, ui.compact, True),
    ("Test ratio", "test_ratio", _fmt_ratio, _fmt_ratio, False),
    ("Dependencies", "deps", _fmt_int, ui.compact, True),
)

CSS = """
.tr-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-bottom: 14px;
  min-height: 34px;
}
.tr-ranges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.tr-rng.on {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent);
  font-weight: 600;
}
.tr-card .card-body {
  overflow: hidden;
}
.tr-stat {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 30px;
  margin-bottom: 6px;
  flex: none;
  min-width: 0;
}
.tr-val {
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.02em;
  line-height: 1.15;
  font-variant-numeric: tabular-nums;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tr-chart {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
}
.tr-chart svg {
  max-height: 100%;
}
.tr-empty {
  font-size: 13px;
  text-align: center;
  padding: 0 12px;
}
"""


def _codebase_name(cid: str) -> str:
    card = store.load_json(cid, "card")
    if isinstance(card, dict) and card.get("name"):
        return str(card["name"])
    core = store.load_scan(cid)
    if isinstance(core, dict) and core.get("name"):
        return str(core["name"])
    root = store.root_for(cid)
    if root:
        return Path(root).name or root
    return cid


def _normalize_range(value: object) -> str:
    if value is None:
        return "90"
    rng = str(value).strip().lower()
    return rng if rng in _VALID_RANGES else "90"


def _filter_scans(scans: list[dict], rng: str, now: float) -> list[dict]:
    valid = [
        s for s in scans
        if isinstance(s, dict) and isinstance(s.get("at"), (int, float))
    ]
    valid.sort(key=lambda s: float(s["at"]))
    if rng == "all":
        return valid
    cutoff = now - int(rng) * 86400.0
    return [s for s in valid if float(s["at"]) >= cutoff]


def render(cid: str, range: str = "90") -> str:
    rng = _normalize_range(range)
    cid_q = quote(str(cid), safe="")
    name = _codebase_name(cid)

    scans = store.load_history(cid)
    in_range = _filter_scans(scans, rng, time.time())

    range_links = []
    for key, label in _RANGES:
        on = " on" if key == rng else ""
        aria = ' aria-current="page"' if key == rng else ""
        range_links.append(
            f'<a class="chip tr-rng{on}" href="/c/{cid_q}/trends?range={key}"{aria}>{ui.esc(label)}</a>'
        )

    bar_html = (
        f'<div class="tr-bar">'
        f'<nav class="tr-ranges" aria-label="Time range">{"".join(range_links)}</nav>'
        f'<a class="chip" href="/c/{cid_q}/compare">{ui.icon("trend", 14)}<span>Compare two scans</span></a>'
        f'</div>'
    )

    cards_html: list[str] = []
    for title, key, val_fmt, axis_fmt, invert in _METRICS:
        pts: list[tuple[float, float]] = [
            (float(s["at"]), float(s[key]))
            for s in in_range
            if not isinstance(s.get(key), bool)
            and isinstance(s.get(key), (int, float))
            and math.isfinite(float(s[key]))
        ]
        if pts:
            latest_text = val_fmt(pts[-1][1])
        else:
            latest_text = "–"

        if len(pts) >= 2:
            pill_html = ui.pill(pts[-1][1], pts[0][1], invert=invert)
            chart_html = charts_trend.line_chart(pts, fmt=axis_fmt, height=144)
        else:
            pill_html = ""
            chart_html = '<div class="tr-empty muted">Needs two scans in this range.</div>'

        body = (
            f'<div class="tr-stat"><span class="tr-val">{ui.esc(latest_text)}</span>{pill_html}</div>'
            f'<div class="tr-chart">{chart_html}</div>'
        )
        cards_html.append(ui.card(title, body, cls="tr-card", height=260))

    content = (
        ui.page_head(cid, "trends")
        + bar_html
        + f'<div class="grid-2">{"".join(cards_html)}</div>'
    )
    return ui.shell(f"{name} · Trends", content, active_id=cid, extra_css=CSS)
