"""Home all-codebases sortable table section (PAGES 3.6, R21, R24, R25, R26, R32).

Approved rules (R0b, R21, R32, W27-12, W27-13, W27-15):
- One row per folder in recent.json, default order by name (case-insensitive, then cid).
- Filter input stays pinned above the scrolling table box (data-filter="#all").
- Name column has a working-now dot (<span class="live-dot" data-live-dot="<cid>">),
  a link to /c/<cid> with full path as tooltip, and a muted 'not git' badge when scanned
  and not a git repository (matching PAGES 3.3).
- Grade sorts numerically by card['score']; Change shows '–' when prev_loc is None and
  sorts by numeric percent delta; missing values pass None so app.js keeps '–' at bottom.
- Loose ends counts digest.view_flags(card, job_status, now) (excludes 'not_git', includes
  view-time missing / scan_failed / stale_scan); non-zero counts link to /c/<cid>/loose.
- Never-scanned folders show '–' in number columns (unless a view-time loose-end flag applies).
"""
from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

from codestats import charts_trend, digest, jobs, store, ui
from codestats.analyzers import health as health_mod

CSS = """
.home-table .card-body {
  overflow: hidden;
  gap: 10px;
}
.htbl-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex: none;
  min-width: 0;
}
.htbl-scroll {
  flex: 1 1 auto;
  min-height: 0;
  width: 100%;
  overflow: auto;
  -webkit-overflow-scrolling: touch;
}
.htbl-scroll .tbl-wrap {
  overflow: visible;
}
.htbl-scroll thead th {
  position: sticky;
  top: 0;
  background: var(--card);
  z-index: 1;
}
.htbl-name {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  max-width: 240px;
  min-width: 0;
}
.htbl-link {
  font-weight: 600;
  color: var(--fg);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.htbl-link:hover {
  color: var(--accent);
  text-decoration: underline;
}
.htbl-loose {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 22px;
  height: 20px;
  padding: 0 6px;
  border-radius: 999px;
  background: var(--amber-bg);
  color: var(--amber);
  font-size: 11.5px;
  font-weight: 600;
}
.htbl-loose:hover {
  text-decoration: underline;
}
.htbl-acts {
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
}
.htbl-bar-info {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  font-size: 12px;
  color: var(--muted);
}
.htbl-bar-note {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
@media (max-width: 760px) {
  .htbl-bar-note {
    display: none;
  }
}
.htbl-grade {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 210px;
  min-width: 0;
  white-space: nowrap;
  color: inherit;
  text-decoration: none;
}
.htbl-grade:hover .htbl-why {
  color: var(--accent);
  text-decoration: underline;
}
.htbl-score {
  font-size: 12px;
  font-weight: 600;
  color: var(--fg);
  font-variant-numeric: tabular-nums;
  flex: none;
}
.htbl-why {
  font-size: 11.5px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
"""

_HEADERS = [
    ("Name", ""),
    ("Grade & drivers", ""),
    ("Lines of code", "r"),
    ("Change", "r"),
    ("Trend", ""),
    ("Commits 26 wk", "r"),
    ("Last commit", "r"),
    ("With AI", "r"),
    ("Loose ends", "r"),
    ("Test ratio", "r"),
    ("TODOs", "r"),
    ("Scanned", "r"),
    ("Actions", "r"),
]


def _job_map() -> dict[str, dict[str, Any]]:
    try:
        data = jobs.status_all()
        if isinstance(data, dict) and isinstance(data.get("jobs"), dict):
            return data["jobs"]
    except Exception:
        pass
    return {}


def _is_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _change_cell(loc: Any, prev_loc: Any) -> tuple[str, float | None]:
    if not (_is_num(loc) and _is_num(prev_loc)):
        return '<span class="muted">–</span>', None
    cur_f = float(loc)
    prev_f = float(prev_loc)
    pill_html = ui.pill(cur_f, prev_f) or '<span class="muted">–</span>'
    if prev_f == 0:
        pct = 100.0 if cur_f > 0 else (-100.0 if cur_f < 0 else 0.0)
    else:
        pct = round((cur_f - prev_f) / abs(prev_f) * 100.0, 4)
    return pill_html, pct


def render(cards: list[dict[str, Any]], since_ts: float) -> str:
    """Render the filter box and sortable All codebases table."""
    del since_ts  # Unused by table section; part of the home_sections interface.
    card_list = [c for c in (cards or ()) if isinstance(c, dict)]
    card_list.sort(key=lambda c: ((str(c.get("name") or "")).lower(), str(c.get("cid") or "")))

    jobs_by_cid = _job_map()
    now = time.time()

    rows: list[list[tuple[str, Any]]] = []
    for c in card_list:
        cid = str(c.get("cid") or "")
        root = str(c.get("root") or "")
        name = str(c.get("name") or root or cid)
        scanned_ts = c.get("scanned_ts")
        scanned = _is_num(scanned_ts)
        is_git = bool(c.get("is_git")) if scanned else False
        href = f"/c/{quote(cid, safe='')}"

        badges = ""
        if scanned and not is_git:
            badges += '<span class="tag" title="Not a git repository">not git</span>'
        if c.get("missing"):
            badges += '<span class="tag bad" title="Folder missing on disk">missing</span>'

        name_html = (
            f'<div class="htbl-name" title="{ui.esc(root)}">'
            f'<span class="live-dot" data-live-dot="{ui.esc(cid)}"></span>'
            f'<a class="htbl-link" href="{href}">{ui.esc(name)}</a>'
            f"{badges}"
            f"</div>"
        )
        name_cell = (name_html, name.lower())

        grade = c.get("grade") if scanned else None
        score = c.get("score") if scanned and _is_num(c.get("score")) else None
        hdata = store.load_analysis(cid, "health") if scanned and cid else None
        if isinstance(hdata, dict):
            if grade is None:
                grade = hdata.get("grade")
            if score is None and _is_num(hdata.get("score")):
                score = hdata.get("score")
        why_short = health_mod.drivers_summary(hdata, limit=2) if isinstance(hdata, dict) else ""
        why_tip = health_mod.drivers_tooltip(hdata) if isinstance(hdata, dict) else ""
        if scanned and grade:
            score_html = f'<span class="htbl-score">{int(score)}</span>' if score is not None else ""
            why_html = f'<span class="htbl-why">{ui.esc(why_short)}</span>' if why_short else ""
            tip_attr = f' title="{ui.esc(why_tip)}"' if why_tip else ""
            grade_html = (
                f'<a class="htbl-grade" href="{href}#why-grade"{tip_attr}>'
                f'{ui.grade_badge(grade)}{score_html}{why_html}</a>'
            )
        else:
            grade_html = ui.grade_badge(None)
        grade_cell = (grade_html, float(score) if score is not None else None)

        loc = c.get("loc") if scanned and _is_num(c.get("loc")) else None
        loc_cell = (f"{int(loc):,}" if loc is not None else '<span class="muted">–</span>', int(loc) if loc is not None else None)

        prev_loc = c.get("prev_loc") if scanned else None
        change_cell = _change_cell(loc, prev_loc)

        spark_vals = c.get("spark") if scanned and isinstance(c.get("spark"), (list, tuple)) else []
        trend_cell = (charts_trend.sparkline(spark_vals), None)

        c26 = c.get("commits_26w") if (scanned and is_git and _is_num(c.get("commits_26w"))) else None
        c26_cell = (f"{int(c26):,}" if c26 is not None else '<span class="muted">–</span>', int(c26) if c26 is not None else None)

        last_ts = c.get("last_ts") if (scanned and is_git and _is_num(c.get("last_ts"))) else None
        last_cell = (
            ui.esc(ui.rel_time(last_ts)) if last_ts is not None else '<span class="muted">–</span>',
            float(last_ts) if last_ts is not None else None,
        )

        ai_share = c.get("ai_share") if (scanned and is_git and _is_num(c.get("ai_share"))) else None
        if ai_share is not None:
            ai_pct = round(float(ai_share) * 100.0)
            ai_cell: tuple[str, Any] = (f"{ai_pct}%", round(float(ai_share) * 100.0, 2))
        else:
            ai_cell = ('<span class="muted">–</span>', None)

        flags = digest.view_flags(c, jobs_by_cid.get(cid), now)
        n_flags = len(flags)
        if n_flags > 0:
            flag_tip = ", ".join(str(f[0]).replace("_", " ") for f in flags if isinstance(f, (list, tuple)) and f)
            loose_html = (
                f'<a class="htbl-loose" href="{href}/loose" title="{ui.esc(flag_tip)}">'
                f"{n_flags}</a>"
            )
            loose_cell: tuple[str, Any] = (loose_html, n_flags)
        elif scanned:
            loose_cell = ('<span class="muted">0</span>', 0)
        else:
            loose_cell = ('<span class="muted">–</span>', None)

        tr = c.get("test_ratio") if (scanned and _is_num(c.get("test_ratio"))) else None
        tr_cell = (f"{float(tr):.2f}" if tr is not None else '<span class="muted">–</span>', round(float(tr), 4) if tr is not None else None)

        todos = c.get("todos") if (scanned and _is_num(c.get("todos"))) else None
        todos_cell = (f"{int(todos):,}" if todos is not None else '<span class="muted">–</span>', int(todos) if todos is not None else None)

        scanned_cell = (
            ui.esc(ui.rel_time(scanned_ts)) if scanned else '<span class="muted">–</span>',
            float(scanned_ts) if scanned else None,
        )

        acts_html = (
            f'<div class="htbl-acts">'
            f'<button type="button" class="chip sm" data-rescan="{ui.esc(cid)}" title="Rescan {ui.esc(name)}">'
            f'{ui.icon("refresh", 13)}<span>Rescan</span></button>'
            f'<button type="button" class="btn danger sm" data-forget="{ui.esc(cid)}" title="Remove {ui.esc(name)}">'
            f'{ui.icon("trash", 13)}<span>Remove</span></button>'
            f"</div>"
        )
        acts_cell = (acts_html, None)

        rows.append([
            name_cell,
            grade_cell,
            loc_cell,
            change_cell,
            trend_cell,
            c26_cell,
            last_cell,
            ai_cell,
            loose_cell,
            tr_cell,
            todos_cell,
            scanned_cell,
            acts_cell,
        ])

    filter_bar = (
        '<div class="htbl-bar">'
        '<input type="search" class="filter-input" data-filter="#all" '
        'placeholder="Filter codebases…" aria-label="Filter codebases" autocomplete="off">'
        '<div class="htbl-bar-info">'
        '<span class="htbl-bar-note">Grade (0–100): tests, complexity, duplication, secrets, loops &amp; git hygiene</span>'
        '<button type="button" class="chip sm" data-grade-help>How grades work</button>'
        "</div>"
        "</div>"
    )
    tbl_html = ui.table(
        _HEADERS,
        rows,
        table_id="all",
        sortable=True,
        empty="No codebases yet. Add a folder above to get started.",
    )
    return f'{filter_bar}<div class="htbl-scroll">{tbl_html}</div>'
