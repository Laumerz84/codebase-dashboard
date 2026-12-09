"""Day activity page (/day/<YYYY-MM-DD>) (PAGES 8, CONTRACTS 1, 3, 6.1, 13, 14).

Display rules:
- R11: Badly formed day (non-YYYY-MM-DD or invalid calendar date) returns `None` so
  `server.py` responds with HTTP 404 inside the normal shell.
- W32-10: Pre-filter each codebase in `store.load_cards()` by `history.days.get(day)` (> 0);
  use `history.recent` when it covers all commits for `day` (`len(recent) < 500` or
  `matched == expected_count` / `day` strictly newer than the oldest `recent` day), else
  fall back to `commits.json` for that codebase only.
- W32-11 / R53-R54: Commit rows show `who_badge(author, False)` plus `who_badge(helper, ai)`
  when `helper` is non-empty (else `who_badge(author, ai)`).
- W32-13: Commits inside each codebase card are newest-first with 24-hour local `HH:MM` time;
  previous and next day links always point to `day - 1` and `day + 1`; show `YYYY-MM-DD`
  subtly when the year differs from the current year.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote

from codestats import store, ui

_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MAX_TEXT = 200
_RECENT_CAP = 500
_CARD_BOX_H = 240

CSS = """
.day-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 16px;
  margin-bottom: 14px;
}
.day-title-wrap {
  min-width: 0;
}
.day-title-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
  min-width: 0;
}
.day-iso {
  font-family: var(--mono);
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
}
.day-summary {
  margin-top: 4px;
  font-size: 13px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  line-height: 1.4;
}
.day-nav {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
}
.day-cb-link {
  color: var(--accent);
  font-weight: 500;
  margin-left: 8px;
}
.day-cb-link:hover {
  text-decoration: underline;
}
.day-row {
  display: grid;
  grid-template-columns: 46px minmax(0, 210px) minmax(0, 1fr) 108px;
  gap: 10px;
  align-items: center;
  min-height: 38px;
  padding: 7px 6px;
  border-bottom: 1px solid var(--line);
  font-size: 13px;
}
.day-row:last-child {
  border-bottom: 0;
}
.day-time {
  font-family: var(--mono);
  font-size: 12px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.day-who {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  overflow: hidden;
}
.day-who .who {
  max-width: 112px;
  flex: 0 1 auto;
}
.day-subj {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--fg);
}
.day-diff {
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
@media (max-width: 760px) {
  .day-row {
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-rows: auto auto;
    gap: 3px 8px;
    padding: 8px 4px;
  }
  .day-subj {
    grid-column: 1 / 2;
    grid-row: 1;
  }
  .day-diff {
    grid-column: 2 / 3;
    grid-row: 1;
  }
  .day-who {
    grid-column: 1 / 2;
    grid-row: 2;
  }
  .day-time {
    grid-column: 2 / 3;
    grid-row: 2;
    text-align: right;
  }
}
"""


def _local_day(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def _local_hhmm(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%H:%M")
    except (TypeError, ValueError, OSError, OverflowError):
        return "––:––"


def _who_badges(author: Any, helper: Any, ai: Any) -> str:
    author_s = str(author or "").strip()[:_MAX_TEXT] or "Unknown"
    helper_s = str(helper or "").strip()[:_MAX_TEXT]
    if helper_s:
        return ui.who_badge(author_s, False) + ui.who_badge(helper_s, bool(ai))
    return ui.who_badge(author_s, bool(ai))


def _commits_for_day(cid: str, day: str, history: dict[str, Any]) -> list[dict[str, Any]]:
    """Return commits on `day` for `cid` (newest first), using `recent` fast-path + `commits.json` fallback."""
    days_map = history.get("days")
    if not isinstance(days_map, dict):
        return []
    expected = int(days_map.get(day) or 0)
    if expected <= 0:
        return []

    recent = history.get("recent") if isinstance(history.get("recent"), list) else []
    recent_hits: list[dict[str, Any]] = []
    for c in recent:
        if isinstance(c, dict) and _local_day(c.get("ts")) == day:
            recent_hits.append({
                "h": str(c.get("h") or ""),
                "ts": c.get("ts"),
                "author": str(c.get("author") or ""),
                "helper": str(c.get("helper") or ""),
                "ai": bool(c.get("ai", False)),
                "subject": str(c.get("subject") or ""),
                "added": int(c.get("added") or 0),
                "removed": int(c.get("removed") or 0),
            })

    oldest_recent_day = _local_day(recent[-1].get("ts")) if recent and isinstance(recent[-1], dict) else ""
    recent_is_complete = (
        len(recent) < _RECENT_CAP
        or len(recent_hits) >= expected
        or (oldest_recent_day and day > oldest_recent_day)
    )
    if recent_is_complete:
        return recent_hits

    commits_doc = store.load_json(cid, "commits")
    raw_commits = commits_doc.get("commits") if isinstance(commits_doc, dict) else None
    if not isinstance(raw_commits, list):
        return recent_hits

    full_hits: list[dict[str, Any]] = []
    for c in reversed(raw_commits):
        if not isinstance(c, dict):
            continue
        if _local_day(c.get("ts")) != day:
            continue
        added = 0
        removed = 0
        for f in c.get("files") or ():
            if isinstance(f, (list, tuple)) and len(f) >= 2:
                added += int(f[0] or 0)
                removed += int(f[1] or 0)
        full_hits.append({
            "h": str(c.get("h") or ""),
            "ts": c.get("ts"),
            "author": str(c.get("author") or ""),
            "helper": str(c.get("helper") or ""),
            "ai": bool(c.get("ai", False)),
            "subject": str(c.get("subject") or ""),
            "added": added,
            "removed": removed,
        })
    return full_hits


def _render_commit_rows(commits: list[dict[str, Any]]) -> str:
    rows: list[str] = []
    for c in commits:
        hhmm = _local_hhmm(c.get("ts"))
        who_html = _who_badges(c.get("author"), c.get("helper"), c.get("ai"))
        subj_raw = str(c.get("subject") or "").strip()[:_MAX_TEXT] or "(no message)"
        subj_esc = ui.esc(subj_raw)
        added = int(c.get("added") or 0)
        removed = int(c.get("removed") or 0)
        rows.append(
            f'<div class="day-row">'
            f'<span class="day-time">{ui.esc(hhmm)}</span>'
            f'<span class="day-who">{who_html}</span>'
            f'<span class="day-subj" title="{subj_esc}">{subj_esc}</span>'
            f'<span class="day-diff"><span class="diff-add">+{added:,}</span>'
            f'<span class="diff-del">−{removed:,}</span></span>'
            f'</div>'
        )
    return "".join(rows)


def render(day: str) -> str | None:
    """Render the Day page for `YYYY-MM-DD`, or `None` for a badly formed date (R11)."""
    if not isinstance(day, str) or not _DAY_RE.match(day):
        return None
    try:
        dt = date.fromisoformat(day)
    except ValueError:
        return None

    prev_day = (dt - timedelta(days=1)).isoformat()
    next_day = (dt + timedelta(days=1)).isoformat()
    label = ui.day_label(day)
    year_html = f'<span class="day-iso">{ui.esc(day)}</span>' if dt.year != date.today().year else ""

    groups: list[tuple[str, str, list[dict[str, Any]]]] = []
    total_commits = 0
    total_ai = 0

    for card in store.load_cards():
        cid = str(card.get("cid") or "")
        if not cid:
            continue
        history = store.load_analysis(cid, "history")
        if not isinstance(history, dict):
            continue
        commits = _commits_for_day(cid, day, history)
        if not commits:
            continue
        name = str(card.get("name") or cid)
        groups.append((cid, name, commits))
        total_commits += len(commits)
        total_ai += sum(1 for c in commits if c.get("ai"))

    total_repos = len(groups)
    summary = (
        f"{total_commits:,} {'commit' if total_commits == 1 else 'commits'} "
        f"in {total_repos:,} {'codebase' if total_repos == 1 else 'codebases'}, "
        f"{total_ai:,} with an AI co-author"
    )

    head = (
        f'<div class="day-head">'
        f'<div class="day-title-wrap">'
        f'<div class="day-title-row">'
        f'<h1 title="{ui.esc(day)}">{ui.esc(label)}</h1>{year_html}'
        f'</div>'
        f'<div class="day-summary">{ui.esc(summary)}</div>'
        f'</div>'
        f'<nav class="day-nav" aria-label="Day navigation">'
        f'<a class="chip" href="/day/{ui.esc(prev_day)}">{ui.icon("arrow-left", 14)}<span>Previous day</span></a>'
        f'<a class="chip" href="/day/{ui.esc(next_day)}"><span>Next day</span>{ui.icon("arrow-right", 14)}</a>'
        f'</nav>'
        f'</div>'
    )

    if not groups:
        body = ui.card("Commits", ui.empty("No commits on this day.", _CARD_BOX_H))
    else:
        cards_html: list[str] = []
        for cid, name, commits in groups:
            n = len(commits)
            href = f"/c/{quote(cid, safe='')}/activity"
            sub = (
                f"{n:,} {'commit' if n == 1 else 'commits'}"
                f'<a class="day-cb-link" href="{href}">Activity →</a>'
            )
            cards_html.append(ui.card(name, ui.scroll_list(_render_commit_rows(commits), _CARD_BOX_H), sub=sub))
        body = f'<div class="stack">{"".join(cards_html)}</div>'

    return ui.shell(f"{label} · Day", head + body, active_id="", extra_css=CSS)
