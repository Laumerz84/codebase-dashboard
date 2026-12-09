"""Home screen Your year in code section (PAGES 3.5, R4, R23, R24, W26-14).

Approved rules (R0b, R4, R23, R24, R53-R54):
- Sums `history.days` across every recent codebase via store.load_analysis(cid, "history")
  and draws charts_trend.calendar(total_days, weeks=53, href="/day/{day}").
- Summary line under the calendar shows the latest day with commits in `history.days`:
  `<a href="/day/<day>">{ui.day_label(day)}</a>: <n> commits in <m> codebases`
  (singular/plural in plain English), or `No commits yet.` when none exist.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from codestats import charts_trend, store, ui

CSS = """
.home-cal {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  flex: 1 1 auto;
}
.home-cal-foot {
  font-size: 12px;
  line-height: 20px;
  height: 20px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  font-variant-numeric: tabular-nums;
  flex: none;
}
.home-cal-day {
  color: var(--fg);
  font-weight: 600;
}
.home-cal-day:hover {
  color: var(--accent);
  text-decoration: underline;
}
"""


def render(cards: list[dict[str, Any]], since_ts: float) -> str:
    """Render the 53-week commit calendar summed across all codebases."""
    del since_ts
    safe_cards = list(cards) if isinstance(cards, list) else []

    total_days: dict[str, int] = {}
    codebases_per_day: dict[str, int] = {}
    seen_cids: set[str] = set()

    for c in safe_cards:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("cid") or "")
        if not cid or cid in seen_cids:
            continue
        seen_cids.add(cid)

        try:
            hist = store.load_analysis(cid, "history")
        except Exception:
            hist = None
        if not isinstance(hist, dict):
            continue
        days_map = hist.get("days")
        if not isinstance(days_map, dict):
            continue

        for day, raw_count in days_map.items():
            if not isinstance(day, str) or len(day) != 10:
                continue
            try:
                count = int(raw_count)
            except (TypeError, ValueError):
                continue
            if count <= 0:
                continue
            total_days[day] = total_days.get(day, 0) + count
            codebases_per_day[day] = codebases_per_day.get(day, 0) + 1

    cal_html = charts_trend.calendar(total_days, weeks=53, href="/day/{day}")

    if total_days:
        latest_day = max(total_days.keys())
        n_commits = total_days[latest_day]
        m_codebases = codebases_per_day.get(latest_day, 0)
        commit_word = "commit" if n_commits == 1 else "commits"
        cb_word = "codebase" if m_codebases == 1 else "codebases"
        day_href = f"/day/{quote(latest_day, safe='')}"
        day_text = ui.day_label(latest_day)
        foot_html = (
            f'<div class="home-cal-foot">'
            f'<a class="home-cal-day" href="{day_href}" title="{ui.esc(latest_day)}">{ui.esc(day_text)}</a>: '
            f'<span class="num">{n_commits:,}</span> {commit_word} in '
            f'<span class="num">{m_codebases:,}</span> {cb_word}'
            f"</div>"
        )
    else:
        foot_html = '<div class="home-cal-foot">No commits yet.</div>'

    return f'<div class="home-cal">{cal_html}{foot_html}</div>'
