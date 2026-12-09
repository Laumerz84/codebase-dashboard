"""Trend, sparkline, year-calendar, and stacked-bar charts (CONTRACTS 14, R23)."""
from __future__ import annotations

import html
import itertools
import math
from datetime import date, datetime, timedelta
from typing import Callable, Iterable, Mapping, Sequence

from codestats.charts import FONT, LANG_COLORS
from codestats.ui import compact

_GRAD_ID = itertools.count(1)

_HEAT_FALLBACKS = (
    "#ebedf0",
    "#cfe0ff",
    "#8fb3ff",
    "#4d7dff",
    "#1e4fd6",
)

_STACK_COLORS = (
    *LANG_COLORS,
    "var(--lang-6, #ec4899)",
    "var(--lang-7, #6366f1)",
)

_OTHER_COLOR = "var(--muted, #98a2b3)"


def _esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def _fmt_ts(ts: float, span_seconds: float) -> str:
    try:
        dt = datetime.fromtimestamp(ts)
    except (OSError, OverflowError, ValueError):
        return ""
    if span_seconds < 2 * 86400:
        return dt.strftime("%b %d %H:%M").replace(" 0", " ")
    if span_seconds > 365 * 86400:
        return dt.strftime("%b '%y")
    return dt.strftime("%b %d").replace(" 0", " ")


def line_chart(
    points: Iterable[Sequence[float]] | None,
    fmt: Callable[[float], str] = compact,
    height: int = 150,
) -> str:
    """Line chart for [(ts, value)] with viewBox 640 x height, y/date labels, and end dot."""
    W = 640
    H = max(80, int(height))
    L, R, T, B = 58, 12, 12, H - 26
    formatter = fmt or compact

    pts = [
        (float(t), float(v))
        for t, v in (points or ())
        if t is not None and v is not None and math.isfinite(float(t)) and math.isfinite(float(v))
    ]
    if len(pts) < 2:
        return (
            f'<div class="chart-empty" style="width:100%;aspect-ratio:{W}/{H};max-height:{H}px;'
            f'display:flex;align-items:center;justify-content:center;'
            f'color:var(--muted,#6b7280);font-size:13px;font-family:{FONT}">'
            f'Not enough history yet.</div>'
        )

    pts.sort(key=lambda p: p[0])
    vals = [v for _, v in pts]
    lo, hi = min(vals), max(vals)
    if hi == lo:
        if lo == 0:
            lo, hi = 0.0, 1.0
        elif abs(lo) < 1:
            pad = max(0.1, abs(lo) * 0.2)
            lo = max(0.0, lo - pad) if lo > 0 else lo - pad
            hi = hi + pad
        else:
            pad = max(1.0, abs(lo) * 0.1)
            lo = max(0.0, lo - pad) if lo > 0 else lo - pad
            hi = hi + pad
    else:
        pad = (hi - lo) * 0.08
        lo = max(0.0, lo - pad) if min(vals) >= 0 else lo - pad
        hi = hi + pad
    if hi <= lo:
        hi = lo + 1.0

    t_min, t_max = pts[0][0], pts[-1][0]
    span = t_max - t_min
    plot_w = W - L - R
    plot_h = B - T
    if span > 0:
        xs = [L + (t - t_min) / span * plot_w for t, _ in pts]
    else:
        xs = [L + i * plot_w / (len(pts) - 1) for i in range(len(pts))]
    ys = [B - (v - lo) / (hi - lo) * plot_h for v in vals]

    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    area = f"{xs[0]:.1f},{B} {line} {xs[-1]:.1f},{B}"

    ax_style = f"fill:var(--muted,#6b7280);font-size:11px;font-family:{FONT};font-variant-numeric:tabular-nums"
    grid_parts: list[str] = []
    for i in range(4):
        v = lo + (hi - lo) * i / 3
        y = B - plot_h * i / 3
        grid_parts.append(
            f'<line x1="{L}" y1="{y:.1f}" x2="{W - R}" y2="{y:.1f}" class="gl" '
            f'style="stroke:var(--line,#e7eaf0);stroke-width:1"/>'
            f'<text x="{L - 8}" y="{y + 4:.1f}" class="ax" text-anchor="end" '
            f'style="{ax_style}">{_esc(formatter(v))}</text>'
        )

    label_parts: list[str] = []
    n_ticks = 5 if span >= 3600 else 2
    for k in range(n_ticks):
        frac = k / (n_ticks - 1)
        x = L + frac * plot_w
        t = t_min + frac * span
        anchor = "start" if k == 0 else ("end" if k == n_ticks - 1 else "middle")
        label_parts.append(
            f'<text x="{x:.1f}" y="{H - 6}" class="ax" text-anchor="{anchor}" '
            f'style="{ax_style}">{_esc(_fmt_ts(t, span))}</text>'
        )

    gid = f"lc-{next(_GRAD_ID)}"
    last_label = _esc(formatter(vals[-1]))
    return (
        f'<svg viewBox="0 0 {W} {H}" class="chart line-chart" role="img" aria-label="Trend line chart" '
        f'style="width:100%;height:auto;max-height:{H}px;aspect-ratio:{W}/{H};display:block">'
        f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" style="stop-color:var(--accent,#3366ff)" stop-opacity=".18"/>'
        f'<stop offset="1" style="stop-color:var(--accent,#3366ff)" stop-opacity="0"/>'
        f'</linearGradient></defs>'
        f'{"".join(grid_parts)}'
        f'<polygon points="{area}" fill="url(#{gid})"/>'
        f'<polyline points="{line}" fill="none" style="stroke:var(--accent,#3366ff)" '
        f'stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
        f'<circle cx="{xs[-1]:.1f}" cy="{ys[-1]:.1f}" r="4" '
        f'style="fill:var(--card,#fff);stroke:var(--accent,#3366ff)" stroke-width="2">'
        f'<title>{last_label}</title></circle>'
        f'{"".join(label_parts)}</svg>'
    )


def sparkline(values: Iterable[float] | None, width: int = 120, height: int = 28) -> str:
    """Compact fixed-size inline sparkline SVG."""
    W = max(20, int(width))
    H = max(12, int(height))
    vals = [float(v) for v in (values or ()) if v is not None and math.isfinite(float(v))]
    svg_open = (
        f'<svg width="{W}" height="{H}" viewBox="0 0 {W} {H}" class="spark" '
        f'role="img" aria-label="Trend" style="display:block;width:{W}px;height:{H}px;flex:none">'
    )

    if not vals:
        mid = H / 2
        return (
            f'{svg_open}<line x1="3" y1="{mid:.1f}" x2="{W - 3}" y2="{mid:.1f}" '
            f'style="stroke:var(--line,#e7eaf0);stroke-width:1.2" stroke-dasharray="2 3"/></svg>'
        )

    if len(vals) == 1:
        mid = H / 2
        tip = _esc(compact(vals[0]))
        return (
            f'{svg_open}<line x1="3" y1="{mid:.1f}" x2="{W - 6}" y2="{mid:.1f}" '
            f'style="stroke:var(--line,#e7eaf0);stroke-width:1.2"/>'
            f'<circle cx="{W - 4}" cy="{mid:.1f}" r="2.2" style="fill:var(--muted,#6b7280)">'
            f'<title>{tip}</title></circle></svg>'
        )

    pad_x, pad_y = 3.0, 4.0
    lo, hi = min(vals), max(vals)
    xs = [pad_x + i * (W - 2 * pad_x) / (len(vals) - 1) for i in range(len(vals))]
    if hi == lo:
        ys = [H / 2.0] * len(vals)
    else:
        ys = [H - pad_y - (v - lo) / (hi - lo) * (H - 2 * pad_y) for v in vals]

    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    area = f"{xs[0]:.1f},{H - 1} {line} {xs[-1]:.1f},{H - 1}"
    tip = f"{_esc(compact(vals[0]))} to {_esc(compact(vals[-1]))}"
    return (
        f'{svg_open}<title>{tip}</title>'
        f'<polygon points="{area}" style="fill:var(--accent,#3366ff);fill-opacity:.12"/>'
        f'<polyline points="{line}" fill="none" style="stroke:var(--accent,#3366ff)" '
        f'stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"/>'
        f'<circle cx="{xs[-1]:.1f}" cy="{ys[-1]:.1f}" r="2.2" style="fill:var(--accent,#3366ff)"/>'
        f'</svg>'
    )


def calendar(
    days: Mapping[str, int] | None,
    weeks: int = 53,
    href: str = "/day/{day}",
) -> str:
    """Year commit heatmap: weeks x 7 squares of 11px + 2px gaps (689x89 for 53 weeks).

    Rows run Monday (top) to Sunday (bottom). Every day up to today is a link with tooltip,
    inside a sideways-scrollable wrapper so narrow screens never overflow the page.
    """
    n_weeks = max(1, int(weeks))
    cell, gap = 11, 2
    step = cell + gap  # 13 px
    # 53 * 13 = 689 px (1 px margin left & right: 1 + 52*13 + 11 + 1 = 689), 7*11 + 6*2 = 89 px
    W = n_weeks * step
    H = 7 * cell + 6 * gap

    counts = days or {}
    today = date.today()
    this_monday = today - timedelta(days=today.weekday())
    start = this_monday - timedelta(days=(n_weeks - 1) * 7)

    window_days: list[tuple[int, int, str, int]] = []
    mx = 0
    for col in range(n_weeks):
        for row in range(7):
            d = start + timedelta(days=col * 7 + row)
            if d > today:
                continue
            ds = d.isoformat()
            n = max(0, int(counts.get(ds, 0) or 0))
            if n > mx:
                mx = n
            window_days.append((col, row, ds, n))

    rects: list[str] = []
    for col, row, ds, n in window_days:
        if n <= 0:
            lvl = 0
        elif mx <= 4:
            lvl = min(4, n)
        else:
            lvl = min(4, max(1, math.ceil(n / mx * 4)))
        x = 1 + col * step
        y = row * step
        unit = "commit" if n == 1 else "commits"
        tip = f"{n} {unit} on {ds}"
        fb = _HEAT_FALLBACKS[lvl]
        rect = (
            f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" '
            f'class="cal-cell heat-{lvl}" style="fill:var(--heat-{lvl},{fb})">'
            f'<title>{_esc(tip)}</title></rect>'
        )
        if href:
            url = _esc(href.format(day=ds))
            rects.append(f'<a href="{url}">{rect}</a>')
        else:
            rects.append(rect)

    return (
        f'<div class="cal-wrap" style="overflow-x:auto;overflow-y:hidden;max-width:100%">'
        f'<svg width="{W}" height="{H}" viewBox="0 0 {W} {H}" class="cal" '
        f'role="img" aria-label="Commit activity calendar" '
        f'style="display:block;width:{W}px;height:{H}px">'
        f'{"".join(rects)}</svg></div>'
    )


def stacked_bar(parts: Iterable[Sequence[object]] | None, height: int = 18) -> str:
    """Horizontal stacked bar of top 8 parts plus 'Other', with 1 fixed truncated legend line."""
    H = max(8, int(height))
    cleaned: list[tuple[str, float]] = []
    for item in (parts or ()):
        if len(item) < 2:
            continue
        label, raw_val = item[0], item[1]
        if raw_val is None:
            continue
        val = float(raw_val)
        if val > 0 and math.isfinite(val):
            cleaned.append((str(label), val))

    cleaned.sort(key=lambda kv: (-kv[1], kv[0]))

    leg_style = (
        f"margin-top:8px;height:20px;line-height:20px;font-size:12px;"
        f"color:var(--muted,#6b7280);white-space:nowrap;overflow:hidden;"
        f"text-overflow:ellipsis;font-family:{FONT};font-variant-numeric:tabular-nums"
    )
    track_style = (
        f"width:100%;height:{H}px;border-radius:6px;overflow:hidden;"
        f"background:var(--soft,#f1f4f9);display:flex"
    )

    if not cleaned:
        return (
            f'<div class="sbar" style="width:100%">'
            f'<div class="sbar-track" style="{track_style}"></div>'
            f'<div class="sbar-leg" style="{leg_style}">No code lines yet.</div>'
            f'</div>'
        )

    shown: list[tuple[str, float, str, str]] = []
    for i, (label, val) in enumerate(cleaned[:8]):
        color = _STACK_COLORS[i]
        cls = f"lang-{i}" if i < 6 else f"sbar-c{i}"
        shown.append((label, val, color, cls))

    other_val = sum(v for _, v in cleaned[8:])
    if other_val > 0:
        shown.append(("Other", other_val, _OTHER_COLOR, "sbar-other"))

    total = sum(v for _, v, _, _ in shown)
    segs: list[str] = []
    leg_items: list[str] = []
    for label, val, color, cls in shown:
        pct = val / total * 100.0
        esc_label = _esc(label)
        tip = f"{esc_label}: {_esc(compact(val))} ({pct:.1f}%)"
        segs.append(
            f'<span class="sbar-seg {cls}" '
            f'style="width:{pct:.4f}%;height:100%;background:{color};min-width:1px" '
            f'title="{tip}"></span>'
        )
        leg_items.append(
            f'<span class="sbar-item" style="margin-right:12px">'
            f'<i style="display:inline-block;width:8px;height:8px;border-radius:2px;'
            f'background:{color};vertical-align:middle;margin-right:4px"></i>'
            f'<span style="color:var(--fg,#0f172a);font-weight:500">{esc_label}</span> '
            f'{pct:.0f}%</span>'
        )

    return (
        f'<div class="sbar" style="width:100%">'
        f'<div class="sbar-track" style="{track_style}" role="img" aria-label="Lines of code breakdown">'
        f'{"".join(segs)}</div>'
        f'<div class="sbar-leg" style="{leg_style}">{"".join(leg_items)}</div>'
        f'</div>'
    )
