"""Codebase Overview ("welcome-back") page (PAGES 4, CONTRACTS 1/5/6.1/6.9/6.10/8/14).

Approved rules (R0b, R12, R25, R32, R53-R54, W28-7..W28-12):
- Loose-end tile count and flag list use digest.view_flags(card, jobs.status(cid), now),
  excluding 'not_git' and including view-time flags ('missing', 'scan_failed', 'stale_scan').
- Health parts link to their explaining tabs: Tests -> stats; Tangle, Duplicated code,
  Busy files without tests, Possible secrets -> risks; Import loops -> graph; Loose ends -> loose
  (matched by label with CONTRACTS 6.10 table order fallback).
- README fallback (when no 'about' briefing exists) reads up to 12 lines (max 1,000 chars) of
  the first root README* file (README.md, README.txt, README.rst, README, case-insensitive),
  redacted via config.redact_lines, or shows "No briefing or README yet." when absent.
- Reusable parts link `where` via ui.file_link(..., linked=(where in store.code_paths(cid))).
- Commit rows show author's who_badge and, when helper is non-empty, helper's who_badge too.
- Both briefing buttons are hidden when settings["briefs"] == "off".
"""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from codestats import brief, config, digest, jobs, settings, store, ui
from codestats.analyzers import health as health_mod

_README_MAX_LINES = 12
_README_MAX_CHARS = 1000
_SESSION_ACTIVE_SECS = 180.0

_HEALTH_TAB_BY_LABEL: dict[str, str] = {
    "tests": "stats",
    "tangle": "risks",
    "duplicated code": "risks",
    "busy files without tests": "risks",
    "possible secrets": "risks",
    "import loops": "graph",
    "loose ends": "loose",
}
_HEALTH_TABS_BY_INDEX: tuple[str, ...] = (
    "stats",
    "risks",
    "risks",
    "risks",
    "risks",
    "graph",
    "loose",
)

CSS = """
.ov-page { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.ov-card .ct { align-items: center; }
.ov-card .cs { overflow: visible; flex: none; display: inline-flex; align-items: center; gap: 8px; }
.ov-card .empty-box { flex: 1 1 auto; min-height: 0; }
.ov-kpis .kpi { height: 96px; overflow: hidden; }
.ov-kpis .kv-val { display: inline-flex; align-items: center; gap: 8px; }
.ov-score { font-size: 15px; font-weight: 600; color: var(--fg); }
.ov-foot-link { color: var(--accent); font-weight: 500; }
.ov-foot-link:hover { text-decoration: underline; }

.ov-about-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
  gap: 14px;
  min-height: 0;
  flex: 1 1 auto;
}
.ov-about-main, .ov-about-run {
  min-width: 0;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.ov-about-run {
  border-left: 1px solid var(--line);
  padding-left: 14px;
}
.ov-oneliner { margin: 0; font-weight: 600; color: var(--fg); line-height: 1.4; }
.ov-bullets { margin: 0; padding-left: 16px; display: flex; flex-direction: column; gap: 3px; font-size: 12.5px; color: var(--fg); }
.ov-state { font-size: 12px; color: var(--muted); }
.ov-cmd-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
.ov-cmd-list li {
  background: var(--soft);
  border: 1px solid var(--line);
  border-radius: 7px;
  padding: 4px 8px;
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ov-readme {
  margin: 0;
  font-family: var(--mono);
  font-size: 12px;
  line-height: 1.45;
  color: var(--fg);
  white-space: pre-wrap;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.ov-empty-inline { font-size: 12.5px; padding: 4px 0; }

.ov-two-col {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr);
  gap: 14px;
  min-height: 0;
  flex: 1 1 auto;
}
.ov-pane {
  min-width: 0;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.ov-pane-right {
  border-left: 1px solid var(--line);
  padding-left: 14px;
  gap: 10px;
}
.ov-subhead {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--muted);
  flex: none;
}
.ov-more { color: var(--accent); text-transform: none; letter-spacing: 0; font-weight: 500; font-size: 11.5px; }
.ov-more:hover { text-decoration: underline; }
.ov-rows { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.ov-commit-row {
  display: grid;
  grid-template-columns: 72px auto minmax(0, 1fr);
  gap: 8px;
  align-items: center;
  min-width: 0;
  font-size: 12.5px;
  padding: 3px 0;
  border-bottom: 1px solid var(--line);
}
.ov-commit-row:last-child { border-bottom: 0; }
.ov-when { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ov-who-group { display: inline-flex; align-items: center; gap: 4px; flex: none; max-width: 210px; overflow: hidden; }
.ov-subj { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }

.ov-flag-row, .ov-sess-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
  font-size: 12.5px;
  padding: 3px 0;
  border-bottom: 1px solid var(--line);
}
.ov-flag-row:last-child, .ov-sess-row:last-child { border-bottom: 0; }
.ov-flag-row:hover .ov-flag-label { color: var(--accent); }
.ov-flag-label, .ov-sess-title {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ov-sess-meta { display: inline-flex; align-items: center; gap: 6px; flex: none; }

.ov-week-meta { margin-bottom: 4px; flex: none; }
.ov-week-summary { margin: 0 0 6px; font-size: 13px; line-height: 1.4; }
.ov-week-cols {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  min-width: 0;
}
.ov-week-list { margin: 2px 0 0; padding-left: 16px; font-size: 12px; color: var(--fg); }

.ov-item-row {
  padding: 7px 0;
  border-bottom: 1px solid var(--line);
  min-width: 0;
}
.ov-item-row:last-child { border-bottom: 0; }
.ov-item-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}
.ov-item-name {
  font-weight: 600;
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.ov-item-where { flex: 0 1 55%; min-width: 0; text-align: right; }
.ov-item-what {
  font-size: 12px;
  color: var(--muted);
  margin-top: 2px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ov-grade-card td, .ov-grade-card th { padding: 5px 8px; font-size: 12.5px; }
.ov-part-link { font-weight: 600; color: var(--fg); }
.ov-part-link:hover, .ov-detail-link:hover { color: var(--accent); text-decoration: underline; }
.ov-pen-bad { color: var(--red); font-weight: 600; }

@media (max-width: 760px) {
  .ov-about-grid, .ov-two-col, .ov-week-cols {
    grid-template-columns: minmax(0, 1fr);
    flex: 0 0 auto;
  }
  .ov-about-main, .ov-about-run, .ov-pane {
    overflow-y: visible;
  }
  .ov-about-run, .ov-pane-right {
    border-left: 0;
    border-top: 1px solid var(--line);
    padding-left: 0;
    padding-top: 10px;
  }
  .ov-commit-row {
    grid-template-columns: 64px minmax(0, 1fr);
  }
  .ov-who-group {
    grid-column: 1 / -1;
    max-width: 100%;
  }
}
"""


def _plural(n: int, singular: str, plural: str | None = None) -> str:
    word = singular if n == 1 else (plural or f"{singular}s")
    return f"{n} {word}"


def _flag_label(kind: str, count: Any) -> str:
    try:
        n = int(count)
    except (TypeError, ValueError):
        n = 0
    if kind == "missing":
        return "Folder missing"
    if kind == "scan_failed":
        return "Last scan failed"
    if kind == "unpushed":
        return f"{_plural(n, 'commit')} not pushed"
    if kind == "uncommitted":
        return f"{_plural(n, 'file')} not committed"
    if kind == "unmerged":
        return f"{_plural(n, 'branch', 'branches')} not merged"
    if kind == "worktrees":
        return f"{_plural(n, 'extra working folder')}"
    if kind == "stashes":
        return f"{_plural(n, 'stash', 'stashes')}"
    if kind == "no_remote":
        return "No copy on GitHub or anywhere else"
    if kind == "behind":
        return f"{_plural(n, 'commit')} behind (as of the last fetch)"
    if kind == "stale_scan":
        return f"Not scanned for {_plural(n, 'day')}"
    return kind.replace("_", " ").capitalize()


def _read_readme_preview(root_str: str) -> str:
    if not root_str:
        return ""
    root = Path(root_str)
    try:
        if not root.is_dir():
            return ""
        entries = [p for p in root.iterdir() if p.is_file() and p.name.lower().startswith("readme")]
    except OSError:
        return ""
    if not entries:
        return ""
    priority = {"readme.md": 0, "readme.txt": 1, "readme.rst": 2, "readme": 3}
    entries.sort(key=lambda p: (priority.get(p.name.lower(), 10), p.name.lower()))
    target = entries[0]
    try:
        if target.stat().st_size > config.MAX_TEXT:
            return ""
        raw = target.read_bytes()
    except OSError:
        return ""
    if len(raw) > config.MAX_TEXT or b"\0" in raw[:8192]:
        return ""
    text = config.redact_lines(raw.decode("utf-8", errors="replace"))
    lines = text.splitlines()[:_README_MAX_LINES]
    preview = "\n".join(lines).strip()
    if len(preview) > _README_MAX_CHARS:
        preview = preview[:_README_MAX_CHARS].rstrip() + "…"
    return preview


def _format_brief_date(ts: Any) -> str:
    if not isinstance(ts, (int, float)) or ts <= 0:
        return "–"
    try:
        day_str = datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d")
    except (OSError, ValueError, OverflowError):
        return ui.rel_time(ts)
    return f"{day_str} ({ui.rel_time(ts)})"


def _tab_for_health_part(label: str, idx: int) -> str:
    key = (label or "").strip().lower()
    if key in _HEALTH_TAB_BY_LABEL:
        return _HEALTH_TAB_BY_LABEL[key]
    if 0 <= idx < len(_HEALTH_TABS_BY_INDEX):
        return _HEALTH_TABS_BY_INDEX[idx]
    return "stats"


def _render_about(
    cid: str,
    root_str: str,
    about_entry: dict[str, Any] | None,
    briefs_enabled: bool,
) -> str:
    if isinstance(about_entry, dict) and isinstance(about_entry.get("data"), dict):
        data = about_entry["data"]
        one_liner = str(data.get("one_liner") or "").strip()
        what_list = [str(x).strip() for x in (data.get("what_it_does") or []) if str(x).strip()]
        state = str(data.get("state") or "").strip()
        how_list = [str(x).strip() for x in (data.get("how_to_run") or []) if str(x).strip()]

        left_parts: list[str] = []
        if one_liner:
            left_parts.append(f'<p class="ov-oneliner">{ui.esc(one_liner)}</p>')
        if what_list:
            bullets = "".join(f"<li>{ui.esc(item)}</li>" for item in what_list)
            left_parts.append(f'<ul class="ov-bullets">{bullets}</ul>')
        if state:
            left_parts.append(
                f'<div class="ov-state"><span class="muted">State:</span> {ui.esc(state)}</div>'
            )
        if not left_parts:
            left_parts.append('<div class="ov-empty-inline muted">No summary details in briefing.</div>')

        if how_list:
            cmds = "".join(
                f'<li class="mono" title="{ui.esc(cmd)}">{ui.esc(cmd)}</li>' for cmd in how_list
            )
            run_body = f'<ul class="ov-cmd-list">{cmds}</ul>'
        else:
            run_body = '<div class="ov-empty-inline muted small">No run commands listed.</div>'

        body = (
            '<div class="ov-about-grid">'
            f'<div class="ov-about-main">{"".join(left_parts)}</div>'
            f'<div class="ov-about-run"><div class="ov-subhead"><span>How to run it</span></div>{run_body}</div>'
            "</div>"
        )
        at = about_entry.get("at")
        sub = f'<span class="muted small">Updated {ui.esc(ui.rel_time(at))}</span>' if at else ""
        return ui.card("What this is", body, sub=sub, cls="ov-card ov-about", height=200)

    sub = (
        f'<button type="button" class="btn sm" data-brief="about" data-id="{ui.esc(cid)}">'
        "Write a briefing</button>"
        if briefs_enabled
        else ""
    )
    readme = _read_readme_preview(root_str)
    if readme:
        body = f'<pre class="ov-readme">{ui.esc(readme)}</pre>'
    else:
        body = ui.empty("No briefing or README yet.")
    return ui.card("What this is", body, sub=sub, cls="ov-card ov-about", height=200)


def _render_tiles(
    cid: str,
    scanned: bool,
    is_git: bool | None,
    card: dict[str, Any] | None,
    core: dict[str, Any] | None,
    health: dict[str, Any] | None,
    flags: list[list[Any]],
) -> str:
    cid_q = quote(str(cid), safe="")

    # 1. Lines of code
    loc: int | None = None
    prev_loc: int | None = None
    n_files: int | None = None
    if isinstance(card, dict) and isinstance(card.get("loc"), (int, float)):
        loc = int(card["loc"])
        if isinstance(card.get("prev_loc"), (int, float)):
            prev_loc = int(card["prev_loc"])
        if isinstance(card.get("files"), (int, float)):
            n_files = int(card["files"])
    elif isinstance(core, dict):
        langs = core.get("langs") if isinstance(core.get("langs"), dict) else {}
        loc = sum(
            int(v.get("code", 0))
            for k, v in langs.items()
            if k not in config.NOT_CODE and isinstance(v, dict)
        )
        if isinstance(core.get("n_files"), (int, float)):
            n_files = int(core["n_files"])

    if scanned and loc is not None:
        loc_val = f"{loc:,}"
        loc_pill = ui.pill(loc, prev_loc) if prev_loc is not None else ""
        loc_foot = f"{n_files:,} files" if n_files is not None else "Saved scan"
    else:
        loc_val = "–"
        loc_pill = ""
        loc_foot = "Not scanned yet"
    tile_loc = ui.kpi("Lines of code", "code", loc_val, loc_pill, ui.esc(loc_foot))

    # 2. Grade (with score)
    grade = None
    score_val = None
    if isinstance(health, dict):
        grade = health.get("grade")
        score_val = health.get("score")
    if grade is None and isinstance(card, dict):
        grade = card.get("grade")
    if score_val is None and isinstance(card, dict):
        score_val = card.get("score")

    if grade:
        score_text = f"{int(score_val)} / 100" if isinstance(score_val, (int, float)) else "–"
        tip = health_mod.drivers_tooltip(health) if isinstance(health, dict) else ""
        grade_html = f'{ui.grade_badge(str(grade), title=tip)}<span class="ov-score">{ui.esc(score_text)}</span>'
        drivers = health_mod.drivers_summary(health, limit=2) if isinstance(health, dict) else ""
        grade_foot = drivers or "Health score"
    else:
        grade_html = "–"
        unscored = str(health.get("unscored_reason") or "").strip() if isinstance(health, dict) else ""
        grade_foot = unscored or ("Not measured yet" if scanned else "Not scanned yet")
    tile_grade = ui.kpi("Grade", "shield", grade_html, "", ui.esc(grade_foot))

    # 3. Commits 26 wk
    if not scanned:
        c26_val = "–"
        c26_foot = "Not scanned yet"
    elif is_git is False:
        c26_val = "–"
        c26_foot = "Not a git repository"
    else:
        c26 = (card or {}).get("commits_26w")
        if c26 is None and isinstance(core, dict) and isinstance(core.get("git"), dict):
            c26 = core["git"].get("commits_26w")
        c26_val = f"{int(c26):,}" if isinstance(c26, (int, float)) else "–"
        last_ts = (card or {}).get("last_ts")
        if last_ts is None and isinstance(core, dict) and isinstance(core.get("git"), dict):
            last_ts = core["git"].get("last_ts")
        c26_foot = f"Last commit {ui.rel_time(last_ts)}" if last_ts else "Last 26 weeks"
    tile_commits = ui.kpi("Commits 26 wk", "commit", c26_val, "", ui.esc(c26_foot))

    # 4. Loose ends (count)
    n_flags = len(flags)
    if not scanned and n_flags == 0:
        loose_val = "–"
        loose_foot = "Not scanned yet"
    elif is_git is False and n_flags == 0:
        loose_val = "0"
        loose_foot = "Not a git repository"
    else:
        loose_val = str(n_flags)
        if n_flags == 0:
            loose_foot = "All clear"
        else:
            loose_foot = f'<a class="ov-foot-link" href="/c/{cid_q}/loose">Open loose ends</a>'
    tile_loose = ui.kpi(
        "Loose ends",
        "loose",
        loose_val,
        "",
        loose_foot if n_flags > 0 else ui.esc(loose_foot),
    )

    return f'<div class="kpis ov-kpis">{tile_loc}{tile_grade}{tile_commits}{tile_loose}</div>'


def _render_where_left_off(
    cid: str,
    scanned: bool,
    is_git: bool | None,
    history_data: dict[str, Any] | None,
    flags: list[list[Any]],
    sessions_data: dict[str, Any] | None,
    now: float,
) -> str:
    cid_q = quote(str(cid), safe="")

    # Left column: last 6 commits
    recent_raw = history_data.get("recent") if isinstance(history_data, dict) else None
    recent = [c for c in (recent_raw or []) if isinstance(c, dict)][:6]
    if not scanned:
        commits_body = '<div class="ov-empty-inline muted">Not scanned yet.</div>'
    elif is_git is False:
        commits_body = '<div class="ov-empty-inline muted">Not a git repository.</div>'
    elif not recent:
        commits_body = '<div class="ov-empty-inline muted">No commits yet.</div>'
    else:
        c_rows: list[str] = []
        for c in recent:
            when = ui.rel_time(c.get("ts"))
            author = str(c.get("author") or "").strip()
            helper = str(c.get("helper") or "").strip()
            ai = bool(c.get("ai"))
            subj = str(c.get("subject") or "").strip() or "(no subject)"
            badges = ui.who_badge(author, False)
            if helper:
                badges += ui.who_badge(helper, ai)
            c_rows.append(
                '<div class="ov-commit-row">'
                f'<span class="ov-when muted small">{ui.esc(when)}</span>'
                f'<span class="ov-who-group">{badges}</span>'
                f'<span class="ov-subj" title="{ui.esc(subj)}">{ui.esc(subj)}</span>'
                "</div>"
            )
        commits_body = f'<div class="ov-rows">{"".join(c_rows)}</div>'

    left_col = (
        '<div class="ov-pane">'
        f'<div class="ov-subhead"><span>Last commits</span>'
        f'<a class="ov-more" href="/c/{cid_q}/activity">Activity</a></div>'
        f"{commits_body}"
        "</div>"
    )

    # Right column: loose end flags + last 3 Claude sessions
    if flags:
        f_rows: list[str] = []
        for item in flags:
            kind = str(item[0]) if len(item) >= 1 else ""
            cnt = item[1] if len(item) >= 2 else 0
            since_ts = item[2] if len(item) >= 3 else None
            label = _flag_label(kind, cnt)
            age = ui.rel_time(since_ts)
            f_rows.append(
                f'<a class="ov-flag-row" href="/c/{cid_q}/loose">'
                f'<span class="ov-flag-label" title="{ui.esc(label)}">{ui.esc(label)}</span>'
                f'<span class="muted small">{ui.esc(age)}</span>'
                "</a>"
            )
        flags_body = f'<div class="ov-rows">{"".join(f_rows)}</div>'
    else:
        msg = "Not scanned yet." if not scanned else "No loose ends."
        flags_body = f'<div class="ov-empty-inline muted small">{ui.esc(msg)}</div>'

    sess_raw = sessions_data.get("sessions") if isinstance(sessions_data, dict) else None
    sessions = [s for s in (sess_raw or []) if isinstance(s, dict)][:3]
    if sessions:
        s_rows: list[str] = []
        for s in sessions:
            title = str(s.get("title") or "").strip() or "Untitled session"
            last_ts = s.get("last_ts")
            is_working = isinstance(last_ts, (int, float)) and (now - float(last_ts)) < _SESSION_ACTIVE_SECS
            mark = '<span class="tag good">working now</span>' if is_working else ""
            when = ui.rel_time(last_ts)
            s_rows.append(
                '<div class="ov-sess-row">'
                f'<span class="ov-sess-title" title="{ui.esc(title)}">{ui.esc(title)}</span>'
                f'<span class="ov-sess-meta">{mark}<span class="muted small">{ui.esc(when)}</span></span>'
                "</div>"
            )
        sess_body = f'<div class="ov-rows">{"".join(s_rows)}</div>'
    else:
        msg = "Not scanned yet." if not scanned else "No Claude sessions found."
        sess_body = f'<div class="ov-empty-inline muted small">{ui.esc(msg)}</div>'

    right_col = (
        '<div class="ov-pane ov-pane-right">'
        "<div>"
        f'<div class="ov-subhead"><span>Loose ends</span>'
        f'<a class="ov-more" href="/c/{cid_q}/loose">Loose ends</a></div>'
        f"{flags_body}"
        "</div>"
        "<div>"
        f'<div class="ov-subhead"><span>Claude sessions</span>'
        f'<a class="ov-more" href="/c/{cid_q}/activity">Activity</a></div>'
        f"{sess_body}"
        "</div>"
        "</div>"
    )

    body = f'<div class="ov-two-col">{left_col}{right_col}</div>'
    return ui.card("Where you left off", body, cls="ov-card ov-leftoff", height=260)


def _render_this_week(
    cid: str,
    week_entry: dict[str, Any] | None,
    briefs_enabled: bool,
) -> str:
    sub = (
        f'<button type="button" class="btn sm" data-brief="week" data-id="{ui.esc(cid)}">'
        "Write this week&#39;s briefing</button>"
        if briefs_enabled
        else ""
    )

    if isinstance(week_entry, dict) and isinstance(week_entry.get("data"), dict):
        data = week_entry["data"]
        date_str = _format_brief_date(week_entry.get("at"))
        summary = str(data.get("summary") or "").strip()
        highlights = [str(x).strip() for x in (data.get("highlights") or []) if str(x).strip()]
        left_open = [str(x).strip() for x in (data.get("left_open") or []) if str(x).strip()]

        parts: list[str] = [f'<div class="ov-week-meta muted small">Written {ui.esc(date_str)}</div>']
        if summary:
            parts.append(f'<p class="ov-week-summary">{ui.esc(summary)}</p>')
        if highlights or left_open:
            hl_html = (
                '<ul class="ov-week-list">'
                + "".join(f"<li>{ui.esc(x)}</li>" for x in highlights)
                + "</ul>"
                if highlights
                else '<div class="muted small">None listed.</div>'
            )
            lo_html = (
                '<ul class="ov-week-list">'
                + "".join(f"<li>{ui.esc(x)}</li>" for x in left_open)
                + "</ul>"
                if left_open
                else '<div class="muted small">Nothing left open.</div>'
            )
            parts.append(
                '<div class="ov-week-cols">'
                f'<div><div class="ov-subhead"><span>Highlights</span></div>{hl_html}</div>'
                f'<div><div class="ov-subhead"><span>Left open</span></div>{lo_html}</div>'
                "</div>"
            )
        body = "".join(parts)
    else:
        body = ui.empty("No weekly briefing yet.")

    return ui.card("This week", body, sub=sub, cls="ov-card ov-week", height=160)


def _render_features_and_parts(
    cid: str,
    about_entry: dict[str, Any] | None,
    code_paths: frozenset[str],
) -> str:
    about_data = about_entry.get("data") if isinstance(about_entry, dict) and isinstance(about_entry.get("data"), dict) else None

    features_raw = about_data.get("features") if about_data else None
    features = [f for f in (features_raw or []) if isinstance(f, dict)]
    if features:
        feat_rows: list[str] = []
        for f in features:
            fname = str(f.get("name") or "").strip() or "Feature"
            fwhat = str(f.get("what") or "").strip()
            feat_rows.append(
                '<div class="ov-item-row">'
                f'<div class="ov-item-top"><span class="ov-item-name" title="{ui.esc(fname)}">{ui.esc(fname)}</span></div>'
                f'<div class="ov-item-what" title="{ui.esc(fwhat)}">{ui.esc(fwhat)}</div>'
                "</div>"
            )
        feat_body = f'<div class="ov-rows">{"".join(feat_rows)}</div>'
    else:
        feat_msg = "No features listed in the briefing." if about_data else "Write a briefing to see features."
        feat_body = ui.empty(feat_msg)

    parts_raw = about_data.get("reusable_parts") if about_data else None
    rparts = [p for p in (parts_raw or []) if isinstance(p, dict)]
    if rparts:
        part_rows: list[str] = []
        for p in rparts:
            pname = str(p.get("name") or "").strip() or "Part"
            pwhere = str(p.get("where") or "").strip()
            pwhat = str(p.get("what") or "").strip()
            where_html = (
                f'<span class="ov-item-where">{ui.file_link(cid, pwhere, linked=(pwhere in code_paths))}</span>'
                if pwhere
                else ""
            )
            part_rows.append(
                '<div class="ov-item-row">'
                f'<div class="ov-item-top"><span class="ov-item-name" title="{ui.esc(pname)}">{ui.esc(pname)}</span>{where_html}</div>'
                f'<div class="ov-item-what" title="{ui.esc(pwhat)}">{ui.esc(pwhat)}</div>'
                "</div>"
            )
        parts_body = f'<div class="ov-rows">{"".join(part_rows)}</div>'
    else:
        parts_msg = "No reusable parts listed in the briefing." if about_data else "Write a briefing to see reusable parts."
        parts_body = ui.empty(parts_msg)

    feat_card = ui.card("Features", feat_body, cls="ov-card ov-list-card", height=240)
    parts_card = ui.card("Reusable parts", parts_body, cls="ov-card ov-list-card", height=240)
    return f'<div class="grid-2 ov-pair">{feat_card}{parts_card}</div>'


def _render_why_grade(
    cid: str,
    scanned: bool,
    health: dict[str, Any] | None,
) -> str:
    cid_q = quote(str(cid), safe="")
    parts = health.get("parts") if isinstance(health, dict) and isinstance(health.get("parts"), list) else []

    if parts:
        indexed_parts: list[tuple[float, int, str, str]] = []
        for idx, entry in enumerate(parts):
            if not isinstance(entry, (list, tuple)) or len(entry) < 3:
                continue
            label = str(entry[0] or "")
            raw_pen = entry[1]
            detail = str(entry[2] or "")
            try:
                pen = float(raw_pen)
            except (TypeError, ValueError):
                pen = 0.0
            indexed_parts.append((pen, idx, label, detail))
        # Sort active deductions largest-first so what drove the grade is immediately on top.
        indexed_parts.sort(key=lambda item: (-item[0], item[1]))

        rows: list[list[Any]] = []
        for pen, idx, label, detail in indexed_parts:
            tab = _tab_for_health_part(label, idx)
            href = f"/c/{cid_q}/{tab}"
            cap = health_mod.PART_CAPS.get(label)
            if pen > 0:
                pen_str = f"-{pen:g} / {cap}" if cap else f"-{pen:g}"
                pen_cls = "ov-pen-bad"
            else:
                pen_str = f"0 / {cap}" if cap else "0"
                pen_cls = "muted"
            rows.append([
                f'<a class="ov-part-link" href="{href}">{ui.esc(label)}</a>',
                f'<span class="{pen_cls}">{ui.esc(pen_str)}</span>',
                f'<a class="ov-detail-link muted" href="{href}" title="{ui.esc(detail)}">{ui.esc(detail)}</a>',
            ])
        body = ui.table(
            [("Factor", ""), ("Deduction", "r"), ("What was measured", "")],
            rows,
            empty="No grade details available.",
        )
        score_v = health.get("score") if isinstance(health, dict) else None
        grade_v = health.get("grade") if isinstance(health, dict) else None
        drivers = health_mod.drivers_summary(health, limit=3)
        help_btn = '<button type="button" class="chip sm" data-grade-help>How grades work</button>'
        if grade_v and isinstance(score_v, (int, float)):
            drv_txt = f" · {drivers}" if drivers else ""
            sub = f'<span class="muted small">Grade {ui.esc(str(grade_v))} · {int(score_v)} / 100{ui.esc(drv_txt)}</span>{help_btn}'
        else:
            sub = help_btn
    else:
        unscored = str(health.get("unscored_reason") or "").strip() if isinstance(health, dict) else ""
        msg = "Not scanned yet." if not scanned else (unscored or "Health grade not measured yet.")
        body = ui.empty(msg)
        sub = '<button type="button" class="chip sm" data-grade-help>How grades work</button>'

    return f'<div id="why-grade">{ui.card("What drove this grade", body, sub=sub, cls="ov-card ov-grade-card", height=300)}</div>'


def render(cid: str) -> str:
    """Render the Overview (/c/<cid>) welcome-back page."""
    now = time.time()
    root_str = store.root_for(cid) or ""
    card = store.load_json(cid, "card")
    core = store.load_scan(cid)
    scanned = isinstance(card, dict) or isinstance(core, dict)

    missing = False
    if root_str:
        try:
            missing = not Path(root_str).is_dir()
        except OSError:
            missing = True

    if isinstance(card, dict):
        card_eff = dict(card)
        card_eff["missing"] = missing
    else:
        card_eff = {
            "cid": cid,
            "root": root_str,
            "scanned_ts": core.get("scanned_ts") if isinstance(core, dict) else None,
            "missing": missing,
            "flags": [],
        }

    job_status = jobs.status(cid)
    flags = digest.view_flags(card_eff, job_status, now)

    is_git: bool | None = None
    if isinstance(card, dict) and "is_git" in card:
        is_git = bool(card["is_git"])
    elif isinstance(core, dict) and "is_git" in core:
        is_git = bool(core["is_git"])

    name = str(
        (card or {}).get("name")
        or (core or {}).get("name")
        or (Path(root_str).name if root_str else "")
        or cid
    )

    try:
        briefs_doc = brief.load(cid) or {}
    except Exception:
        briefs_doc = {}
    about_entry = briefs_doc.get("about") if isinstance(briefs_doc, dict) else None
    week_entry = briefs_doc.get("week") if isinstance(briefs_doc, dict) else None

    try:
        briefs_enabled = (settings.load() or {}).get("briefs") != "off"
    except Exception:
        briefs_enabled = True

    history_data = store.load_analysis(cid, "history")
    sessions_data = store.load_analysis(cid, "sessions")
    health_data = store.load_analysis(cid, "health")
    code_paths = store.code_paths(cid)

    sections = [
        ui.page_head(cid, "overview"),
        '<div class="ov-page">',
        _render_about(cid, root_str, about_entry, briefs_enabled),
        _render_tiles(cid, scanned, is_git, card, core, health_data, flags),
        _render_where_left_off(cid, scanned, is_git, history_data, flags, sessions_data, now),
        _render_this_week(cid, week_entry, briefs_enabled),
        _render_features_and_parts(cid, about_entry, code_paths),
        _render_why_grade(cid, scanned, health_data),
        "</div>",
    ]
    return ui.shell(f"{name} · Overview", "".join(sections), active_id=cid, extra_css=CSS)
