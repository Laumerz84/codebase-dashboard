"""Codebase Stats page (/c/<cid>/stats, PAGES 11, R3, R12, R23, R25, R26)."""
from __future__ import annotations

import math
from pathlib import Path

from codestats import charts, store, ui
from codestats.config import NOT_CODE

CSS = """
.stats-kpis .kpi {
  height: 96px;
  overflow: hidden;
}
.stats-cols {
  margin-top: 12px;
}
.stats-growth {
  display: grid;
  grid-template-columns: 190px minmax(0, 1fr);
  gap: 14px;
  align-items: center;
}
.stats-gl-left {
  min-width: 0;
}
.stats-gl-right {
  min-width: 0;
}
.stats-big {
  font-size: 34px;
  font-weight: 700;
  letter-spacing: -0.03em;
  line-height: 1.1;
  margin-bottom: 6px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.stats-delta {
  display: flex;
  align-items: center;
  gap: 6px;
  min-height: 22px;
  overflow: hidden;
  white-space: nowrap;
}
.stats-delta-lbl {
  font-size: 12px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.stats-mini {
  margin-top: 16px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.8;
}
.stats-mini span {
  color: var(--fg);
  font-weight: 600;
}
.stats-sub {
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 12px 14px;
  margin-top: 12px;
}
.stats-subt {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-weight: 600;
  font-size: 12.5px;
  color: var(--fg);
  margin-bottom: 10px;
}
.stats-segs {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.stats-seg {
  min-width: 0;
  padding-bottom: 8px;
  border-bottom: 4px solid var(--c, var(--line));
  border-radius: 0 0 3px 3px;
}
.stats-seg-empty {
  border-bottom-color: var(--soft);
}
.stats-segt {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  font-size: 12.5px;
  color: var(--fg);
  min-width: 0;
}
.stats-segt span:last-child {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.stats-dot {
  width: 8px;
  height: 8px;
  border-radius: 3px;
  background: var(--c, var(--line));
  flex: none;
}
.stats-segv {
  font-size: 18px;
  font-weight: 700;
  line-height: 1.25;
  margin-top: 3px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.stats-segm {
  font-size: 11.5px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.stats-hotspots tbody tr {
  height: 36px;
}
.stats-hotspots td {
  padding-top: 6px;
  padding-bottom: 6px;
}
.stats-hotspots tr.tbl-empty td {
  padding: 6px 10px;
  white-space: nowrap;
}
.stats-score {
  display: inline-flex;
  gap: 3px;
  vertical-align: middle;
}
.stats-score i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--line);
}
.stats-score i.on {
  background: var(--amber);
}
.stats-hlist {
  display: flex;
  flex-direction: column;
}
.stats-hrow {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(48px, 1fr) 64px;
  gap: 8px;
  align-items: center;
  height: 34px;
  border-top: 1px solid var(--line);
}
.stats-hrow:first-child {
  border-top: 0;
}
.stats-hn {
  min-width: 0;
  overflow: hidden;
}
.stats-hrow .track span {
  background: var(--green);
}
.stats-tlist {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
}
.stats-trow {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  height: 28px;
  border-top: 1px solid var(--line);
}
.stats-trow-file {
  min-width: 0;
  overflow: hidden;
}
.stats-weekday {
  width: 100%;
  max-width: 300px;
  margin: 0 auto;
}
.stats-foot {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.stats-note {
  margin-top: 3px;
}
.stats-dep {
  border-top: 1px solid var(--line);
  padding: 7px 0;
}
.stats-dep:first-child {
  border-top: 0;
}
.stats-dep summary {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  list-style: none;
}
.stats-dep summary::-webkit-details-marker {
  display: none;
}
.stats-dep-file {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--mono);
  font-size: 12px;
}
.stats-dep-names {
  margin: 4px 0 0;
  word-break: break-word;
}
.stats-hist {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto 72px;
  gap: 8px;
  align-items: center;
  height: 32px;
  border-top: 1px solid var(--line);
  font-size: 12.5px;
}
.stats-hist:first-child {
  border-top: 0;
}
.stats-hist-lbl {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.stats-hist-pill {
  text-align: right;
}
.stats-hist-foot {
  margin-top: 8px;
  height: 18px;
  line-height: 18px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
@media (max-width: 760px) {
  .stats-growth {
    grid-template-columns: minmax(0, 1fr);
  }
  .stats-segs {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
"""

_WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _norm_path(raw: str) -> str:
    return (raw or "").replace("\\", "/")


def _prev_scan(core: dict, scans: list[dict]) -> dict | None:
    """Return the scan to compare `core` against, safe mid-scan (R6, W36-5)."""
    if not scans:
        return None
    last = scans[-1]
    if not isinstance(last, dict):
        return None
    same_label = bool(core.get("scanned_at")) and last.get("label") == core.get("scanned_at")
    same_window = False
    if core.get("scanned_ts") is not None and last.get("at") is not None:
        try:
            same_window = abs(float(core["scanned_ts"]) - float(last["at"])) < 3600
        except (TypeError, ValueError):
            same_window = False
    if same_label or same_window:
        return scans[-2] if len(scans) >= 2 and isinstance(scans[-2], dict) else None
    return last


def _render_kpis(d: dict | None, cur: dict | None, prev: dict | None) -> str:
    if not d or not cur:
        tiles = (
            ui.kpi("Lines of code", "code", "–", "", "Not scanned yet")
            + ui.kpi("Disk size", "disk", "–", "", "Not scanned yet")
            + ui.kpi("Commits", "commit", "–", "", "Not scanned yet")
            + ui.kpi("Test ratio", "flask", "–", "", "Not scanned yet")
        )
        return f'<div class="kpis stats-kpis">{tiles}</div>'

    e = ui.esc
    g = d.get("git") if isinstance(d.get("git"), dict) else None
    p = prev or {}
    langs_dict = d.get("langs") if isinstance(d.get("langs"), dict) else {}
    code_langs = [v for k, v in langs_dict.items() if k not in NOT_CODE and isinstance(v, dict)]
    comment_total = sum(int(v.get("comment") or 0) for v in code_langs)
    loc = int(cur.get("loc") or 0)
    density = comment_total / max(1, loc + comment_total) * 100

    loc_foot = (
        f'vs. {int(p["loc"]):,} last scan'
        if prev and p.get("loc") is not None
        else f"{comment_total:,} comments · {density:.0f}% density"
    )
    bytes_foot = (
        f'vs. {e(ui.fmt_bytes(p["bytes"]))} last scan'
        if prev and p.get("bytes") is not None
        else f'{int(cur.get("files") or 0):,} files'
    )
    if g:
        c26 = int(g.get("commits_26w") or 0)
        ctot = int(g.get("commits_total") or 0)
        c_foot = "last 26 weeks · " + (
            f'vs. {int(p["commits_26w"]):,} last scan'
            if prev and p.get("commits_26w") is not None
            else f"{ctot:,} total"
        )
        commits_tile = ui.kpi(
            "Commits",
            "commit",
            f"{c26:,}",
            ui.pill(cur.get("commits_26w"), p.get("commits_26w")),
            c_foot,
        )
    else:
        commits_tile = ui.kpi("Commits", "commit", "–", "", "Not a git repository")

    t_ratio = float(cur.get("test_ratio") or 0.0)
    test_files = int((d.get("test") or {}).get("files") or 0)
    test_foot = (
        f'vs. {float(p["test_ratio"]):.2f} last scan'
        if prev and p.get("test_ratio") is not None
        else f"{test_files} test files"
    )

    tiles = (
        ui.kpi("Lines of code", "code", f"{loc:,}", ui.pill(loc, p.get("loc")), loc_foot)
        + ui.kpi("Disk size", "disk", e(ui.fmt_bytes(cur.get("bytes"))), ui.pill(cur.get("bytes"), p.get("bytes")), bytes_foot)
        + commits_tile
        + ui.kpi("Test ratio", "flask", f"{t_ratio:.2f}", ui.pill(t_ratio, p.get("test_ratio")), test_foot)
    )
    return f'<div class="kpis stats-kpis">{tiles}</div>'


def _render_growth(d: dict | None, cur: dict | None, scans: list[dict]) -> str:
    e = ui.esc
    if not d or not cur:
        empty_segs = "".join(
            '<div class="stats-seg stats-seg-empty">'
            '<div class="stats-segt"><span class="stats-dot"></span><span class="muted">–</span></div>'
            '<div class="stats-segv muted">–</div><div class="stats-segm">&nbsp;</div></div>'
            for _ in range(4)
        )
        body = (
            f'<div class="stats-growth">'
            f'<div class="stats-gl-left"><div class="stats-big muted">–</div>'
            f'<div class="stats-delta"><span class="stats-delta-lbl">Not scanned yet</span></div>'
            f'<div class="stats-mini"><span>–</span> files<br><span>–</span> languages</div></div>'
            f'<div class="stats-gl-right">{charts.area_chart([])}</div></div>'
            f'<div class="stats-sub"><div class="stats-subt">Languages</div>'
            f'<div class="stats-segs">{empty_segs}</div></div>'
        )
        return ui.card("Codebase size", body, sub="lines of code over time")

    g = d.get("git") if isinstance(d.get("git"), dict) else None
    langs_dict = d.get("langs") if isinstance(d.get("langs"), dict) else {}
    langs = sorted(
        ((k, v) for k, v in langs_dict.items() if k not in NOT_CODE and isinstance(v, dict) and v.get("code")),
        key=lambda kv: (-int(kv[1].get("code") or 0), kv[0].lower()),
    )
    loc = int(cur.get("loc") or 0)

    if g:
        code_lines_total = int(d.get("code_lines_total") or 0)
        k = loc / max(1, code_lines_total)
        raw_growth = g.get("growth") or []
        series = [
            (float(pt[0]), round(float(pt[1]) * k))
            for pt in raw_growth
            if isinstance(pt, (list, tuple)) and len(pt) >= 2
        ]
        while len(series) > 2 and series[0][1] == 0 and series[1][1] == 0:
            series = series[1:]
        sub = "lines of code, estimated from git history"
    else:
        series = [
            (float(s["at"]), int(s["loc"]))
            for s in scans
            if isinstance(s, dict) and s.get("at") is not None and s.get("loc") is not None
        ]
        sub = "lines of code per saved scan"

    unit_days = (series[-1][0] - series[0][0]) / 86400.0 if len(series) > 1 else 0.0
    span = f"{round(unit_days / 7)} weeks" if unit_days > 70 else f"{round(unit_days)} days"
    start = series[0][1] if series else 0
    now_v = series[-1][1] if series else loc
    if len(series) > 1:
        growth_pill = (
            f'<span class="pill up">▲ +{e(ui.compact(now_v))}</span>'
            if start == 0 and now_v
            else ui.pill(now_v, start)
        )
        delta_lbl = f"vs. {span} ago"
    else:
        growth_pill = ""
        delta_lbl = "rescan later to see a trend"

    seg_parts: list[str] = []
    for i, (lang_name, stats) in enumerate(langs[:3]):
        code_n = int(stats.get("code") or 0)
        files_n = int(stats.get("files") or 0)
        pct = code_n / max(1, loc) * 100
        seg_parts.append(
            f'<div class="stats-seg lang-{i}">'
            f'<div class="stats-segt"><span class="stats-dot"></span><span title="{e(lang_name)}">{e(lang_name)}</span></div>'
            f'<div class="stats-segv">{code_n:,}</div>'
            f'<div class="stats-segm">{files_n} files · {pct:.0f}%</div></div>'
        )
    rest = sum(int(v.get("code") or 0) for _, v in langs[3:])
    if rest:
        seg_parts.append(
            f'<div class="stats-seg" style="--c:var(--muted)">'
            f'<div class="stats-segt"><span class="stats-dot"></span><span>Other</span></div>'
            f'<div class="stats-segv">{rest:,}</div>'
            f'<div class="stats-segm">{len(langs) - 3} languages</div></div>'
        )
    if not seg_parts:
        seg_parts.append(
            '<div class="stats-seg stats-seg-empty">'
            '<div class="stats-segt"><span class="stats-dot"></span><span class="muted">No code files</span></div>'
            '<div class="stats-segv muted">0</div><div class="stats-segm">&nbsp;</div></div>'
        )
    while len(seg_parts) < 4:
        seg_parts.append(
            '<div class="stats-seg stats-seg-empty">'
            '<div class="stats-segt">&nbsp;</div>'
            '<div class="stats-segv">&nbsp;</div><div class="stats-segm">&nbsp;</div></div>'
        )

    body = (
        f'<div class="stats-growth">'
        f'<div class="stats-gl-left">'
        f'<div class="stats-big">{e(ui.compact(now_v))}</div>'
        f'<div class="stats-delta">{growth_pill}<span class="stats-delta-lbl">{e(delta_lbl)}</span></div>'
        f'<div class="stats-mini"><span>{int(d.get("n_files") or 0):,}</span> files<br>'
        f'<span>{len(langs)}</span> languages</div></div>'
        f'<div class="stats-gl-right">{charts.area_chart(series)}</div></div>'
        f'<div class="stats-sub"><div class="stats-subt">Languages</div>'
        f'<div class="stats-segs">{"".join(seg_parts)}</div></div>'
    )
    return ui.card("Codebase size", body, sub=sub)


def _render_hotspots(cid: str, d: dict | None, code_paths: frozenset[str]) -> str:
    headers = [
        ("Rank", ""),
        ("File", ""),
        ("Language", ""),
        ("Lines", "r"),
        ("Changes 90 d", "r"),
        ("Size", "r"),
        ("Hotspot", ""),
    ]
    sub = "size × how often it changed (90 days)"
    if not d:
        tbl = ui.table(headers, [], rows_fixed=8, empty="Not scanned yet.")
        return ui.card("Hotspot files", tbl, sub=sub, cls="stats-hotspots")

    e = ui.esc
    hs = [h for h in (d.get("hotspots") or []) if isinstance(h, dict)][:8]
    mx_churn = max((int(h.get("churn") or 0) for h in hs), default=0) or 1
    rows = []
    for i, h in enumerate(hs, 1):
        norm = _norm_path(str(h.get("path") or ""))
        churn_n = int(h.get("churn") or 0)
        heat = churn_n / mx_churn
        cls = "hot3" if heat > 0.66 else "hot2" if heat > 0.33 else "hot1"
        score_val = float(h.get("score") or 0.0)
        score = max(1, min(5, math.ceil(score_val * 5)))
        dots = "".join(f'<i class="{"on" if k < score else ""}"></i>' for k in range(5))
        rows.append([
            f'<span class="muted">#{i:02}</span>',
            ui.file_link(cid, norm, linked=(norm in code_paths)),
            f'<span class="lang">{e(h.get("lang") or "–")}</span>',
            f'{int(h.get("lines") or 0):,}',
            f'<span class="pill {cls}">{churn_n}×</span>',
            f'<span class="muted">{e(ui.fmt_bytes(h.get("bytes")))}</span>',
            f'<span class="stats-score" aria-label="{score} of 5">{dots}</span>',
        ])
    tbl = ui.table(headers, rows, rows_fixed=8, empty="No source files.")
    return ui.card("Hotspot files", tbl, sub=sub, cls="stats-hotspots")


def _render_pair(
    cid: str,
    d: dict | None,
    cur: dict | None,
    prev: dict | None,
    code_paths: frozenset[str],
) -> str:
    e = ui.esc
    if not d or not cur:
        heavy_rows = ['<div class="stats-hrow muted">Not scanned yet.</div>'] + [
            '<div class="stats-hrow">&nbsp;</div>' for _ in range(5)
        ]
        heavy_card = ui.card(
            "Heaviest files",
            f'<div class="stats-hlist">{"".join(heavy_rows)}</div>',
            sub="on disk",
            height=304,
        )
        todo_rows = ['<div class="stats-trow muted">&nbsp;</div>' for _ in range(6)]
        todo_body = (
            '<div class="kv"><span class="kv-val muted">–</span></div>'
            '<div class="kf">Not scanned yet</div>'
            f'<div class="stats-tlist">{"".join(todo_rows)}</div>'
        )
        todo_card = ui.card("TODO / FIXME", todo_body, height=304)
        return f'<div class="pair">{heavy_card}{todo_card}</div>'

    raw_heavy = [
        (int(item[0]), str(item[1]))
        for item in (d.get("largest_files") or [])[:6]
        if isinstance(item, (list, tuple)) and len(item) >= 2
    ]
    top_b = (raw_heavy[0][0] if raw_heavy else 0) or 1
    heavy_parts: list[str] = []
    for sz, rel in raw_heavy:
        norm = _norm_path(rel)
        pct = max(0.0, min(100.0, sz / top_b * 100.0))
        heavy_parts.append(
            f'<div class="stats-hrow">'
            f'<div class="stats-hn">{ui.file_link(cid, norm, linked=(norm in code_paths))}</div>'
            f'<div class="track"><span style="width:{pct:.1f}%"></span></div>'
            f'<div class="r small muted">{e(ui.fmt_bytes(sz))}</div></div>'
        )
    if not heavy_parts:
        heavy_parts.append('<div class="stats-hrow muted">No files found.</div>')
    while len(heavy_parts) < 6:
        heavy_parts.append('<div class="stats-hrow">&nbsp;</div>')
    heavy_card = ui.card(
        "Heaviest files",
        f'<div class="stats-hlist">{"".join(heavy_parts)}</div>',
        sub="on disk",
        height=304,
    )

    p = prev or {}
    todo_kinds = d.get("todo_kinds") if isinstance(d.get("todo_kinds"), dict) else {}
    kinds = " · ".join(
        f"{e(k)} {int(v)}"
        for k, v in sorted(todo_kinds.items(), key=lambda kv: (-int(kv[1]), str(kv[0])))
    )
    raw_todos = [
        (str(item[0]), int(item[1]))
        for item in (d.get("todos") or [])[:6]
        if isinstance(item, (list, tuple)) and len(item) >= 2
    ]
    todo_parts: list[str] = []
    for rel, count in raw_todos:
        norm = _norm_path(rel)
        todo_parts.append(
            f'<div class="stats-trow">'
            f'<div class="stats-trow-file">{ui.file_link(cid, norm, linked=(norm in code_paths))}</div>'
            f'<b class="r">{count:,}</b></div>'
        )
    while len(todo_parts) < 6:
        todo_parts.append('<div class="stats-trow">&nbsp;</div>')
    todo_body = (
        f'<div class="kv"><span class="kv-val">{int(d.get("todo_total") or 0):,}</span>'
        f'{ui.pill(cur.get("todos"), p.get("todos"), invert=True)}</div>'
        f'<div class="kf">{kinds or "None in source files"}</div>'
        f'<div class="stats-tlist">{"".join(todo_parts)}</div>'
    )
    todo_card = ui.card("TODO / FIXME", todo_body, height=304)
    return f'<div class="pair">{heavy_card}{todo_card}</div>'


def _render_weekday(d: dict | None) -> str:
    sub = "commits by weekday, last year"
    if not d:
        return ui.card("Most active day", ui.empty("Not scanned yet.", 220), sub=sub, height=296)
    g = d.get("git") if isinstance(d.get("git"), dict) else None
    if not g:
        return ui.card("Most active day", ui.empty("Not a git repository.", 220), sub=sub, height=296)

    e = ui.esc
    days = [max(0, int(v or 0)) for v in (g.get("weekday") or [])][:7]
    if len(days) < 7:
        days.extend([0] * (7 - len(days)))
    busiest = _WEEKDAY_NAMES[days.index(max(days))] if any(days) else "–"
    authors_raw = [
        (str(item[0]), int(item[1]))
        for item in (g.get("authors") or [])[:3]
        if isinstance(item, (list, tuple)) and len(item) >= 2
    ]
    authors = ", ".join(f"{e(a)} ({n})" for a, n in authors_raw)
    authors_plain = ", ".join(f"{a} ({n})" for a, n in authors_raw)
    foot_title = f"{busiest} · {sum(days):,} commits" + (f" · {authors_plain}" if authors_plain else "")
    foot_html = f"<b>{e(busiest)}</b> · {sum(days):,} commits" + (f" · {authors}" if authors else "")
    body = (
        f'<div class="stats-weekday">{charts.weekday_chart(days)}</div>'
        f'<div class="foot stats-foot" title="{e(foot_title)}">{foot_html}</div>'
    )
    return ui.card("Most active day", body, sub=sub, height=296)


def _render_test_gauge(d: dict | None, cur: dict | None) -> str:
    if not d or not cur:
        body = (
            f"{charts.gauge(None)}"
            '<div class="foot center muted">Not scanned yet.</div>'
        )
        return ui.card("Test ratio", body, height=272)

    t_ratio = float(cur.get("test_ratio") or 0.0)
    verdict = "thin" if t_ratio < 0.2 else "fair" if t_ratio < 0.5 else "well tested"
    tag_cls = "good" if t_ratio >= 0.5 else "warn"
    test_info = d.get("test") if isinstance(d.get("test"), dict) else {}
    t_files = int(test_info.get("files") or 0)
    t_lines = int(test_info.get("lines") or 0)
    body = (
        f"{charts.gauge(t_ratio)}"
        f'<div class="foot center"><span class="tag {tag_cls}">{verdict}</span> '
        f'{t_files} test files · {t_lines:,} lines'
        f'<div class="muted small stats-note">'
        f"Target 0.5 or more. Found by names like tests/, test_*.py, *.test.js</div></div>"
    )
    return ui.card("Test ratio", body, height=272)


def _render_deps(d: dict | None, cur: dict | None, prev: dict | None) -> str:
    sub = "declared in manifests"
    if not d or not cur:
        body = (
            '<div class="kv"><span class="kv-val muted">–</span></div>'
            f'{ui.scroll_list(ui.empty("Not scanned yet.", 140), 160)}'
        )
        return ui.card("Dependencies", body, sub=sub)

    e = ui.esc
    p = prev or {}
    deps_raw = [
        (str(item[0]), int(item[1]), list(item[2]) if isinstance(item[2], (list, tuple)) else [])
        for item in (d.get("deps") or [])
        if isinstance(item, (list, tuple)) and len(item) >= 3
    ]
    dep_total = sum(n for _, n, _ in deps_raw)
    if deps_raw:
        items_html = "".join(
            f'<details class="stats-dep"><summary>'
            f'<span class="stats-dep-file" title="{e(_norm_path(fname))}">{e(_norm_path(fname))}</span>'
            f'<b class="r">{n:,}</b></summary>'
            f'<p class="muted small stats-dep-names">{e(", ".join(str(x) for x in names)) or "–"}</p>'
            f"</details>"
            for fname, n, names in deps_raw
        )
    else:
        items_html = ui.empty(
            "No manifest found (requirements.txt, pyproject.toml, package.json, Cargo.toml, go.mod).",
            140,
        )
    body = (
        f'<div class="kv"><span class="kv-val">{dep_total:,}</span>'
        f'{ui.pill(cur.get("deps"), p.get("deps"), invert=True)}</div>'
        f"{ui.scroll_list(items_html, 160)}"
    )
    return ui.card("Dependencies", body, sub=sub)


def _render_history(d: dict | None, scans: list[dict], prev: dict | None) -> str:
    e = ui.esc
    if prev and prev.get("label"):
        sub = f'Compared with {e(prev["label"])}'
    else:
        sub = "lines of code per scan"

    rows: list[str] = []
    valid_scans = [s for s in scans if isinstance(s, dict)]
    if valid_scans:
        start = max(-1, len(valid_scans) - 7)
        for i in range(len(valid_scans) - 1, start, -1):
            s = valid_scans[i]
            before = valid_scans[i - 1] if i > 0 else None
            lbl = e(s.get("label") or "–")
            loc_val = s.get("loc")
            loc_str = f"{int(loc_val):,}" if loc_val is not None else "–"
            if before is not None:
                pill_html = ui.pill(loc_val, before.get("loc"))
            else:
                pill_html = '<span class="muted small">first</span>'
            rows.append(
                f'<div class="stats-hist">'
                f'<span class="stats-hist-lbl" title="{lbl}">{lbl}</span>'
                f'<b class="r">{loc_str}</b>'
                f'<span class="stats-hist-pill">{pill_html}</span></div>'
            )
    else:
        msg = "Not scanned yet." if not d else "No saved scans yet."
        rows.append(f'<div class="stats-hist muted">{e(msg)}</div>')

    while len(rows) < 6:
        rows.append('<div class="stats-hist">&nbsp;</div>')

    if d and d.get("seconds") is not None:
        foot = f'<div class="muted small stats-hist-foot">Scanned in {e(d["seconds"])} s</div>'
    else:
        foot = '<div class="muted small stats-hist-foot">&nbsp;</div>'

    return ui.card("Scan history", f'<div>{"".join(rows)}</div>{foot}', sub=sub, height=296)


def render(cid: str) -> str:
    d = store.load_scan(cid)
    scans = store.load_history(cid)
    code_paths = store.code_paths(cid) if d else frozenset()
    cur = store.summarize(d) if d else None
    prev = _prev_scan(d, scans) if d else None

    root = (d.get("root") if d else None) or store.root_for(cid) or ""
    name = (d.get("name") if d else None) or (Path(root).name if root else "") or cid

    kpis = _render_kpis(d, cur, prev)
    left = _render_growth(d, cur, scans) + _render_hotspots(cid, d, code_paths) + _render_pair(cid, d, cur, prev, code_paths)
    right = _render_weekday(d) + _render_test_gauge(d, cur) + _render_deps(d, cur, prev) + _render_history(d, scans, prev)
    content = (
        f'{ui.page_head(cid, "stats")}'
        f"{kpis}"
        f'<div class="cols stats-cols">'
        f'<div class="stack">{left}</div>'
        f'<div class="stack">{right}</div>'
        f"</div>"
    )
    return ui.shell(f"{name} · Stats", content, active_id=cid, extra_css=CSS)
