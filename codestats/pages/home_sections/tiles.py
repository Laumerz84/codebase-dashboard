"""Home summary tiles section (PAGES 3.1, R4, R24, R32).

Approved rules (R0b, R4, R32, W27-12, W27-14):
- Five tiles rendered as direct children of .home-tiles (no outer card wrapper):
  Codebases, Lines of code, Commits this week, With an AI co-author, Loose ends.
- With an AI co-author = sum(ai_commits_365d) / sum(commits_365d) across scanned
  cards, formatted as whole percent, or '–' when 365-day commits == 0.
- Lines of code and Commits this week show '–' when zero codebases are scanned;
  Codebases shows '0'.
- Loose ends counts codebases with at least one flag from digest.view_flags()
  (excludes 'not_git', includes view-time missing / scan_failed / stale_scan).
"""
from __future__ import annotations

import time
from typing import Any

from codestats import digest, jobs, ui

CSS = """
.home-tiles .kpi {
  padding: 10px 14px;
}
@media (max-width: 760px) {
  .home-tiles .kpi:last-child:nth-child(odd) {
    grid-column: 1 / -1;
  }
}
"""


def _job_map() -> dict[str, dict[str, Any]]:
    try:
        data = jobs.status_all()
        if isinstance(data, dict) and isinstance(data.get("jobs"), dict):
            return data["jobs"]
    except Exception:
        pass
    return {}


def _num(val: Any) -> int:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return int(val)
    return 0


def render(cards: list[dict[str, Any]], since_ts: float) -> str:
    """Render the five top summary tiles for the Home page."""
    del since_ts  # Unused by summary tiles; part of the home_sections interface.
    card_list = [c for c in (cards or ()) if isinstance(c, dict)]
    scanned = [c for c in card_list if c.get("scanned_ts") is not None]

    total_codebases = len(card_list)
    n_scanned = len(scanned)
    if total_codebases == 0:
        cb_foot = "add a folder above"
    elif n_scanned == total_codebases:
        cb_foot = "all scanned"
    else:
        cb_foot = f"{n_scanned:,} of {total_codebases:,} scanned"

    if n_scanned > 0:
        total_loc = sum(_num(c.get("loc")) for c in scanned)
        total_files = sum(_num(c.get("files")) for c in scanned)
        loc_val = ui.compact(total_loc)
        loc_foot = f"{total_files:,} file" if total_files == 1 else f"{total_files:,} files"

        week_total = sum(_num(c.get("week_commits")) for c in scanned)
        week_val = ui.compact(week_total)
        week_foot = "last 7 days"
    else:
        loc_val = "–"
        loc_foot = "not scanned yet"
        week_val = "–"
        week_foot = "last 7 days"

    commits_365d = sum(_num(c.get("commits_365d")) for c in scanned)
    ai_commits_365d = sum(_num(c.get("ai_commits_365d")) for c in scanned)
    if commits_365d > 0:
        ai_val = f"{round(ai_commits_365d / commits_365d * 100)}%"
    else:
        ai_val = "–"
    ai_tip = (
        "Counts Co-Authored-By AI trailers plus trailer-less commits matched by hash or "
        "active turn time to local Antigravity transcripts (~/.gemini/antigravity/brain) over the last 365 days"
    )
    ai_foot = f'<span title="{ui.esc(ai_tip)}">trailers + Antigravity logs, 1 yr</span>'

    jobs_by_cid = _job_map()
    now = time.time()
    loose_codebases = 0
    total_flags = 0
    for c in card_list:
        cid = str(c.get("cid") or "")
        flags = digest.view_flags(c, jobs_by_cid.get(cid), now)
        if flags:
            loose_codebases += 1
            total_flags += len(flags)

    loose_val = ui.compact(loose_codebases)
    if loose_codebases == 0:
        loose_foot = "all clear"
    else:
        flag_word = "item" if total_flags == 1 else "items"
        loose_foot = f"{total_flags:,} {flag_word} to check"

    tiles = [
        ui.kpi("Codebases", "folder", ui.esc(ui.compact(total_codebases)), "", ui.esc(cb_foot)),
        ui.kpi("Lines of code", "code", ui.esc(loc_val), "", ui.esc(loc_foot)),
        ui.kpi("Commits this week", "commit", ui.esc(week_val), "", ui.esc(week_foot)),
        ui.kpi("With an AI co-author", "sparkle", ui.esc(ai_val), "", ai_foot),
        ui.kpi("Loose ends", "loose", ui.esc(loose_val), "", ui.esc(loose_foot)),
    ]
    return "".join(tiles)
