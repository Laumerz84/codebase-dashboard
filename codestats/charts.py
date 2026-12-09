"""Inline SVG charts using CSS variables for light and dark themes."""
from __future__ import annotations

import html
import itertools
import math
from datetime import datetime
from typing import Iterable, Sequence

from codestats.ui import compact

FONT = "'Segoe UI Variable Text','Segoe UI',system-ui,sans-serif"

LANG_COLORS = [
    "var(--lang-0, #3366ff)",
    "var(--lang-1, #10b981)",
    "var(--lang-2, #f59e0b)",
    "var(--lang-3, #8b5cf6)",
    "var(--lang-4, #ef4444)",
    "var(--lang-5, #06b6d4)",
]

LANG_CLASSES = [f"lang-{i}" for i in range(6)]

_GRAD_ID = itertools.count(1)


def _esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def _fmt_date(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts).strftime("%b %d").replace(" 0", " ")
    except (OSError, OverflowError, ValueError):
        return ""


def _empty_box(width: int, height: int, text: str) -> str:
    return (
        f'<div class="chart-empty" style="width:100%;aspect-ratio:{width}/{height};'
        f'max-height:{height}px;display:flex;align-items:center;justify-content:center;'
        f'color:var(--muted,#6b7280);font-size:13px;font-family:{FONT}">'
        f'{_esc(text)}</div>'
    )


def area_chart(series: Iterable[Sequence[float]] | None) -> str:
    """Area chart for (ts, value) pairs with fixed 640x210 viewBox."""
    W, H, L, R, T, B = 640, 210, 52, 10, 12, 178
    pts = [
        (float(t), float(v))
        for t, v in (series or ())
        if t is not None and v is not None
    ]
    if len(pts) < 2:
        return _empty_box(W, H, "Not enough history yet.")

    vals = [v for _, v in pts]
    lo, hi = min(vals), max(vals)
    if hi == lo:
        pad = max(1.0, abs(lo) * 0.1) if lo else 1.0
        lo = max(0.0, lo - pad) if lo >= 0 else lo - pad
        hi = hi + pad
    else:
        pad = (hi - lo) * 0.08
        lo = max(0.0, lo - pad) if min(vals) >= 0 else lo - pad
        hi = hi + pad
    if hi <= lo:
        hi = lo + 1.0

    n = len(pts)
    xs = [L + i * (W - L - R) / (n - 1) for i in range(n)]
    ys = [B - (v - lo) / (hi - lo) * (B - T) for v in vals]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    area = f"{xs[0]:.1f},{B} {line} {xs[-1]:.1f},{B}"

    ax_style = f"fill:var(--muted,#6b7280);font-size:11px;font-family:{FONT};font-variant-numeric:tabular-nums"
    grid_parts: list[str] = []
    for i in range(4):
        v = lo + (hi - lo) * i / 3
        y = B - (B - T) * i / 3
        grid_parts.append(
            f'<line x1="{L}" y1="{y:.1f}" x2="{W - R}" y2="{y:.1f}" class="gl" '
            f'style="stroke:var(--line,#e7eaf0);stroke-width:1"/>'
            f'<text x="{L - 8}" y="{y + 4:.1f}" class="ax" text-anchor="end" '
            f'style="{ax_style}">{_esc(compact(v))}</text>'
        )

    label_indices = sorted({round(k * (n - 1) / 4) for k in range(5)})
    label_parts: list[str] = []
    for pos, idx in enumerate(label_indices):
        anchor = "start" if pos == 0 else ("end" if pos == len(label_indices) - 1 else "middle")
        label_parts.append(
            f'<text x="{xs[idx]:.1f}" y="{H - 8}" class="ax" text-anchor="{anchor}" '
            f'style="{ax_style}">{_esc(_fmt_date(pts[idx][0]))}</text>'
        )

    gid = f"ga-{next(_GRAD_ID)}"
    return (
        f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="Codebase size over time" '
        f'style="width:100%;height:auto;aspect-ratio:{W}/{H};display:block">'
        f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" style="stop-color:var(--accent,#3366ff)" stop-opacity=".28"/>'
        f'<stop offset="1" style="stop-color:var(--accent,#3366ff)" stop-opacity="0"/>'
        f'</linearGradient></defs>'
        f'{"".join(grid_parts)}'
        f'<polygon points="{area}" fill="url(#{gid})"/>'
        f'<polyline points="{line}" fill="none" style="stroke:var(--accent,#3366ff)" '
        f'stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>'
        f'<circle cx="{xs[-1]:.1f}" cy="{ys[-1]:.1f}" r="4.5" '
        f'style="fill:var(--card,#fff);stroke:var(--accent,#3366ff)" stroke-width="2.2">'
        f'<title>{_esc(compact(vals[-1]))}</title></circle>'
        f'{"".join(label_parts)}</svg>'
    )


def weekday_chart(days: Sequence[int] | None) -> str:
    """Commits by weekday (Mon..Sun) with fixed 300x190 viewBox."""
    W, H, B = 300, 190, 156
    vals = [max(0, int(v or 0)) for v in (days or ())][:7]
    if len(vals) < 7:
        vals.extend([0] * (7 - len(vals)))

    mx = max(vals) or 1
    top = vals.index(max(vals))
    names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    ax_style = f"fill:var(--muted,#6b7280);font-size:11px;font-family:{FONT}"
    axhi_style = f"fill:var(--accent,#3366ff);font-weight:600;font-size:11px;font-family:{FONT}"
    val_style = (
        f"fill:var(--fg,#0f172a);font-size:12px;font-weight:700;"
        f"font-family:{FONT};font-variant-numeric:tabular-nums"
    )

    parts: list[str] = []
    for i, (v, name) in enumerate(zip(vals, names)):
        x = 14 + i * 40
        h = max(10.0, v / mx * 120.0)
        is_top = i == top and v > 0
        cls = "bar hi" if is_top else "bar"
        bar_style = "fill:var(--accent,#3366ff)" if is_top else "fill:var(--soft,#f1f4f9)"
        unit = "commit" if v == 1 else "commits"
        parts.append(
            f'<rect x="{x}" y="{B - h:.1f}" width="28" height="{h:.1f}" rx="9" '
            f'class="{cls}" style="{bar_style}"><title>{v} {unit}</title></rect>'
        )
        parts.append(
            f'<text x="{x + 14}" y="{H - 12}" class="ax{" axhi" if is_top else ""}" '
            f'text-anchor="middle" style="{axhi_style if is_top else ax_style}">{name}</text>'
        )
        if is_top:
            parts.append(
                f'<text x="{x + 14}" y="{B - h - 8:.1f}" class="barval" '
                f'text-anchor="middle" style="{val_style}">{v:,}</text>'
            )

    return (
        f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="Commits by weekday" '
        f'style="width:100%;height:auto;aspect-ratio:{W}/{H};display:block">'
        f'{"".join(parts)}</svg>'
    )


def gauge(ratio: float | None) -> str:
    """Semi-circular test-ratio gauge with fixed 240x128 viewBox."""
    W, H = 240, 128
    n, cx, cy, r1, r2 = 41, 120, 112, 74, 96
    valid = ratio is not None and math.isfinite(ratio)
    val = max(0.0, float(ratio)) if valid else 0.0
    f = min(1.0, val) if valid else -1.0
    label = f"{val:.2f}" if valid else "–"

    on_style = "stroke:var(--green,#16a34a);stroke-width:4;stroke-linecap:round"
    off_style = "stroke:var(--line,#e7eaf0);stroke-width:4;stroke-linecap:round"
    ticks: list[str] = []
    for i in range(n):
        a = math.pi * (1 - i / (n - 1))
        on = valid and (i / (n - 1) <= f + 1e-9)
        ticks.append(
            f'<line x1="{cx + r1 * math.cos(a):.1f}" y1="{cy - r1 * math.sin(a):.1f}" '
            f'x2="{cx + r2 * math.cos(a):.1f}" y2="{cy - r2 * math.sin(a):.1f}" '
            f'class="{"tk on" if on else "tk"}" style="{on_style if on else off_style}"/>'
        )

    gv_style = (
        f"fill:var(--fg,#0f172a);font-size:30px;font-weight:700;"
        f"font-family:{FONT};font-variant-numeric:tabular-nums"
    )
    ax_style = f"fill:var(--muted,#6b7280);font-size:11px;font-family:{FONT}"
    return (
        f'<svg viewBox="0 0 {W} {H}" class="chart gauge" role="img" aria-label="Test ratio" '
        f'style="width:100%;max-width:{W}px;height:auto;aspect-ratio:{W}/{H};display:block;margin:0 auto">'
        f'{"".join(ticks)}'
        f'<text x="{cx}" y="{cy - 14}" class="gv" text-anchor="middle" style="{gv_style}">{label}</text>'
        f'<text x="{cx}" y="{cy + 6}" class="ax" text-anchor="middle" style="{ax_style}">'
        f'test lines per source line</text></svg>'
    )
