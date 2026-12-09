"""Codebase Activity page (/c/<cid>/activity).

Display rules:
- Commit rows show `who_badge(author, False)` plus `who_badge(helper, ai)` when `helper` is
  non-empty (if `helper` is empty, `who_badge(author, ai)`).
- "Who" table formats "With AI" as `<count> (<pct>%)` sorted by `ai_commits`, inside a
  fixed-height 8-row scroll box with `rows_fixed=8` when fewer than 8 contributors exist.
- Calendar card and its non-git/unscanned empty state both use 190 px card height.
- Non-repository: Claude sessions render normally; all git sections render same-size empty states.
- Never scanned: all sections render same-size empty states with `–` in KPI tiles.
"""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any

from codestats import charts_trend, store, ui

_MAX_TEXT = 200
_WORKING_NOW_SECS = 180.0
_CAL_CARD_H = 190
_RECENT_BOX_H = 480
_WHO_BOX_H = 344
_SESSIONS_BOX_H = 260

CSS = """
.act-kpis .kpi {
  height: 96px;
  overflow: hidden;
}
.act-method {
  height: 20px;
  line-height: 20px;
  font-size: 12px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.act-cal-wrap {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 8px;
  min-height: 0;
  flex: 1 1 auto;
}
.act-cal-foot {
  font-size: 12px;
  height: 18px;
  line-height: 18px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.act-row {
  display: grid;
  grid-template-columns: 88px minmax(0, 210px) minmax(0, 1fr) 108px 66px;
  gap: 10px;
  align-items: center;
  min-height: 38px;
  padding: 7px 6px;
  border-bottom: 1px solid var(--line);
  font-size: 13px;
}
.act-row:last-child {
  border-bottom: 0;
}
.act-when {
  color: var(--muted);
  font-size: 12px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  font-variant-numeric: tabular-nums;
}
.act-who {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  overflow: hidden;
}
.act-who .who {
  max-width: 112px;
  flex: 0 1 auto;
}
.act-subj {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--fg);
}
.act-diff {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.diff-add {
  color: var(--green);
  font-weight: 600;
}
.diff-del {
  color: var(--red);
  font-weight: 600;
}
.act-files {
  text-align: right;
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.act-person {
  display: inline-block;
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
  vertical-align: bottom;
}
.sess-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 92px 92px 72px minmax(64px, 120px);
  gap: 10px;
  align-items: center;
  min-height: 38px;
  padding: 7px 6px;
  border-bottom: 1px solid var(--line);
  font-size: 13px;
}
.sess-row:last-child {
  border-bottom: 0;
}
.sess-title-wrap {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.sess-title {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
}
.sess-title.untitled {
  color: var(--muted);
  font-weight: 400;
}
.sess-live {
  gap: 5px;
  flex: none;
}
.sess-meta {
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.sess-where {
  display: flex;
  justify-content: flex-end;
  min-width: 0;
}
.sess-where .tag {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
}
@media (max-width: 760px) {
  .act-row {
    grid-template-columns: auto minmax(0, 1fr) auto;
    grid-template-rows: auto auto;
    gap: 3px 8px;
    padding: 8px 4px;
  }
  .act-subj {
    grid-column: 1 / 3;
    grid-row: 1;
  }
  .act-diff {
    grid-column: 3 / 4;
    grid-row: 1;
  }
  .act-when {
    grid-column: 1 / 2;
    grid-row: 2;
  }
  .act-who {
    grid-column: 2 / 3;
    grid-row: 2;
  }
  .act-files {
    grid-column: 3 / 4;
    grid-row: 2;
  }
  .sess-row {
    grid-template-columns: auto auto minmax(0, 1fr);
    grid-template-rows: auto auto;
    gap: 3px 8px;
    padding: 8px 4px;
  }
  .sess-title-wrap {
    grid-column: 1 / 3;
    grid-row: 1;
  }
  .sess-where {
    grid-column: 3 / 4;
    grid-row: 1;
  }
  .sess-started {
    grid-column: 1 / 2;
    grid-row: 2;
    text-align: left;
  }
  .sess-active {
    grid-column: 2 / 3;
    grid-row: 2;
    text-align: left;
  }
  .sess-size {
    grid-column: 3 / 4;
    grid-row: 2;
    text-align: right;
  }
}
"""


def _fmt_stamp(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def _who_badges(author: Any, helper: Any, ai: Any) -> str:
    author_s = str(author or "").strip()[:_MAX_TEXT] or "Unknown"
    helper_s = str(helper or "").strip()[:_MAX_TEXT]
    if helper_s:
        return ui.who_badge(author_s, False) + ui.who_badge(helper_s, bool(ai))
    return ui.who_badge(author_s, bool(ai))


def _render_kpis(scanned: bool, is_git: bool, history: dict[str, Any] | None) -> str:
    if scanned and is_git and isinstance(history, dict):
        totals = history.get("totals") or {}
        commits = int(totals.get("commits") or 0)
        ai_commits = int(totals.get("ai_commits") or 0)
        last_ts = totals.get("last_ts")
        people = history.get("people") or []
        helpers = history.get("helpers") or []

        commits_val = f"{commits:,}"
        commits_foot = (
            f"last commit {ui.esc(ui.rel_time(last_ts))}"
            if commits > 0 and last_ts is not None
            else "no commits yet"
        )
        if commits > 0:
            pct = ai_commits / commits * 100.0
            ai_val = f"{pct:.0f}%"
            ai_foot = f"{ai_commits:,} of {commits:,} · trailers + Antigravity logs"
        else:
            ai_val = "–"
            ai_foot = "trailers + Antigravity logs"

        people_val = f"{len(people):,}"
        if helpers:
            n_h = len(helpers)
            people_foot = f"{n_h:,} co-author" + ("" if n_h == 1 else "s")
        else:
            people_foot = "commit authors"
    else:
        reason = "not scanned yet" if not scanned else ("not a git repository" if not is_git else "not measured")
        commits_val = "–"
        commits_foot = reason
        ai_val = "–"
        ai_foot = "trailers + Antigravity logs"
        people_val = "–"
        people_foot = reason

    method_text = (
        "How AI commits are counted: Co-Authored-By trailers (Claude, Gemini, Antigravity, Copilot, Codex, Cursor, GPT) "
        "plus trailer-less commits matched by commit hash or active session time to local Antigravity transcripts "
        "(~/.gemini/antigravity/brain)."
    )
    tiles = (
        ui.kpi("Commits", "commit", commits_val, "", commits_foot)
        + ui.kpi("With an AI co-author", "sparkle", ai_val, "", ai_foot)
        + ui.kpi("People", "users", people_val, "", people_foot)
    )
    return (
        f'<div class="kpis-3 act-kpis">{tiles}</div>'
        f'<div class="act-method" title="{ui.esc(method_text)}">{ui.esc(method_text)}</div>'
    )


def _render_calendar(scanned: bool, is_git: bool, history: dict[str, Any] | None) -> str:
    if not scanned:
        body = ui.empty("Not scanned yet.", 116)
    elif not is_git:
        body = ui.empty("Not a git repository.", 116)
    elif not isinstance(history, dict):
        body = ui.empty("Commit history not measured.", 116)
    else:
        days = history.get("days") if isinstance(history.get("days"), dict) else {}
        cal_svg = charts_trend.calendar(days, weeks=53, href="/day/{day}")
        active_days = [d for d, n in days.items() if n]
        if active_days:
            latest = max(active_days)
            cnt = int(days.get(latest) or 0)
            unit = "commit" if cnt == 1 else "commits"
            foot = (
                f'Latest active day: <a href="/day/{ui.esc(latest)}">'
                f'{ui.esc(ui.day_label(latest))}</a> ({cnt:,} {unit})'
            )
        else:
            foot = "No commits in this repository."
        body = f'<div class="act-cal-wrap">{cal_svg}<div class="act-cal-foot muted">{foot}</div></div>'
    return ui.card("Commit activity", body, sub="last 53 weeks", height=_CAL_CARD_H)


def _render_recent(scanned: bool, is_git: bool, history: dict[str, Any] | None) -> str:
    sub = ""
    if not scanned:
        inner = ui.empty("Not scanned yet.", _RECENT_BOX_H - 20)
    elif not is_git:
        inner = ui.empty("Not a git repository.", _RECENT_BOX_H - 20)
    elif not isinstance(history, dict):
        inner = ui.empty("Commit history not measured.", _RECENT_BOX_H - 20)
    else:
        recent = history.get("recent") if isinstance(history.get("recent"), list) else []
        totals = history.get("totals") or {}
        total_commits = int(totals.get("commits") or len(recent))
        if total_commits > len(recent) and recent:
            sub = f"showing {len(recent):,} of {total_commits:,}"
        elif recent:
            sub = f"{len(recent):,} {'commit' if len(recent) == 1 else 'commits'}"

        if not recent:
            inner = ui.empty("No commits yet.", _RECENT_BOX_H - 20)
        else:
            rows: list[str] = []
            for c in recent:
                if not isinstance(c, dict):
                    continue
                ts = c.get("ts")
                when_txt = ui.rel_time(ts)
                when_tip = _fmt_stamp(ts)
                who_html = _who_badges(c.get("author"), c.get("helper"), c.get("ai"))
                subj_raw = str(c.get("subject") or "").strip()[:_MAX_TEXT] or "(no message)"
                subj_esc = ui.esc(subj_raw)
                added = int(c.get("added") or 0)
                removed = int(c.get("removed") or 0)
                nfiles = int(c.get("nfiles") or 0)
                files_txt = f"{nfiles:,} {'file' if nfiles == 1 else 'files'}"
                rows.append(
                    f'<div class="act-row">'
                    f'<span class="act-when" title="{ui.esc(when_tip)}">{ui.esc(when_txt)}</span>'
                    f'<span class="act-who">{who_html}</span>'
                    f'<span class="act-subj" title="{subj_esc}">{subj_esc}</span>'
                    f'<span class="act-diff"><span class="diff-add">+{added:,}</span>'
                    f'<span class="diff-del">−{removed:,}</span></span>'
                    f'<span class="act-files">{files_txt}</span>'
                    f'</div>'
                )
            inner = "".join(rows) if rows else ui.empty("No commits yet.", _RECENT_BOX_H - 20)

    return ui.card("Recent commits", ui.scroll_list(inner, _RECENT_BOX_H), sub=sub)


def _render_who(scanned: bool, is_git: bool, history: dict[str, Any] | None) -> str:
    headers = [
        ("Person", ""),
        ("Commits", "r"),
        ("With AI", "r"),
        ("Lines added", "r"),
        ("Lines removed", "r"),
    ]
    rows: list[list[Any]] = []
    sub = ""

    if not scanned:
        empty_msg = "Not scanned yet."
    elif not is_git:
        empty_msg = "Not a git repository."
    elif not isinstance(history, dict):
        empty_msg = "Commit history not measured."
    else:
        empty_msg = "No contributors yet."
        people = history.get("people") if isinstance(history.get("people"), list) else []
        if people:
            sub = f"{len(people):,} {'person' if len(people) == 1 else 'people'}"
        for entry in people:
            if not isinstance(entry, (list, tuple)) or len(entry) < 5:
                continue
            author = str(entry[0] or "").strip()[:_MAX_TEXT] or "Unknown"
            commits = int(entry[1] or 0)
            ai_commits = int(entry[2] or 0)
            added = int(entry[3] or 0)
            removed = int(entry[4] or 0)
            pct = (ai_commits / commits * 100.0) if commits > 0 else 0.0
            author_esc = ui.esc(author)
            rows.append([
                (f'<span class="act-person" title="{author_esc}">{author_esc}</span>', author.lower()),
                (f"{commits:,}", commits),
                (f"{ai_commits:,} ({pct:.0f}%)", ai_commits),
                (f'<span class="diff-add">+{added:,}</span>', added),
                (f'<span class="diff-del">−{removed:,}</span>', removed),
            ])

    tbl = ui.table(
        headers,
        rows,
        table_id="activity-who",
        sortable=True,
        rows_fixed=8,
        empty=empty_msg,
    )
    return ui.card("Who", ui.scroll_list(tbl, _WHO_BOX_H), sub=sub)


def _render_sessions(scanned: bool, sessions_data: dict[str, Any] | None) -> str:
    sub = ""
    if not scanned:
        inner = ui.empty("Not scanned yet.", _SESSIONS_BOX_H - 20)
    elif not isinstance(sessions_data, dict):
        inner = ui.empty("Sessions not measured.", _SESSIONS_BOX_H - 20)
    else:
        items = sessions_data.get("sessions") if isinstance(sessions_data.get("sessions"), list) else []
        total = int(sessions_data.get("count") or len(items))
        if total > len(items) and items:
            sub = f"showing {len(items):,} of {total:,}"
        elif total > 0:
            sub = f"{total:,} {'session' if total == 1 else 'sessions'}"

        if not items:
            inner = ui.empty("No Claude sessions recorded for this codebase.", _SESSIONS_BOX_H - 20)
        else:
            now = time.time()
            rows: list[str] = []
            for s in items:
                if not isinstance(s, dict):
                    continue
                raw_title = str(s.get("title") or "").strip()[:_MAX_TEXT]
                if raw_title:
                    title_html = f'<span class="sess-title" title="{ui.esc(raw_title)}">{ui.esc(raw_title)}</span>'
                else:
                    title_html = '<span class="sess-title untitled">Untitled session</span>'

                last_ts = s.get("last_ts")
                working = False
                if isinstance(last_ts, (int, float)):
                    working = (now - float(last_ts)) < _WORKING_NOW_SECS
                live_html = (
                    '<span class="tag good sess-live"><span class="live-dot on"></span>working now</span>'
                    if working
                    else ""
                )

                first_ts = s.get("first_ts")
                started_txt = ui.rel_time(first_ts)
                active_txt = ui.rel_time(last_ts)
                size_txt = ui.fmt_bytes(s.get("bytes"))
                where_raw = str(s.get("where") or "main").strip()[:80] or "main"
                where_esc = ui.esc(where_raw)

                rows.append(
                    f'<div class="sess-row">'
                    f'<div class="sess-title-wrap">{title_html}{live_html}</div>'
                    f'<span class="sess-meta sess-started" title="Started {_fmt_stamp(first_ts)}">{ui.esc(started_txt)}</span>'
                    f'<span class="sess-meta sess-active" title="Last active {_fmt_stamp(last_ts)}">{ui.esc(active_txt)}</span>'
                    f'<span class="sess-meta sess-size">{ui.esc(size_txt)}</span>'
                    f'<span class="sess-where"><span class="tag" title="{where_esc}">{where_esc}</span></span>'
                    f'</div>'
                )
            inner = "".join(rows) if rows else ui.empty("No Claude sessions recorded for this codebase.", _SESSIONS_BOX_H - 20)

    return ui.card("Claude sessions here", ui.scroll_list(inner, _SESSIONS_BOX_H), sub=sub)


def render(cid: str) -> str:
    """Render the Activity tab for codebase `cid`."""
    core = store.load_scan(cid)
    card_data = store.load_json(cid, "card")
    root = (
        (core.get("root") if isinstance(core, dict) else None)
        or (card_data.get("root") if isinstance(card_data, dict) else None)
        or store.root_for(cid)
        or ""
    )
    name = str(
        (core.get("name") if isinstance(core, dict) else None)
        or (card_data.get("name") if isinstance(card_data, dict) else None)
        or (Path(root).name if root else "")
        or cid
    )

    scanned = isinstance(core, dict)
    is_git = bool(core.get("is_git")) if scanned else False
    history = store.load_analysis(cid, "history") if (scanned and is_git) else None
    sessions_data = store.load_analysis(cid, "sessions") if scanned else None

    sections = (
        ui.page_head(cid, "activity")
        + '<div class="stack">'
        + _render_kpis(scanned, is_git, history)
        + _render_calendar(scanned, is_git, history)
        + _render_recent(scanned, is_git, history)
        + _render_who(scanned, is_git, history)
        + _render_sessions(scanned, sessions_data)
        + "</div>"
    )
    return ui.shell(f"{name} · Activity", sections, active_id=cid, extra_css=CSS)
