"""Home page Loose ends section (PAGES 3.3, R4, R24, R28, R32, W25-11..12).

Approved rules (R0b, R24, R32, W25):
- Renders the inner body of the 220 px Loose ends card drawn by pages/home.py.
- Uses digest.view_flags(card, job_status, now) with jobs.status_all() (no git/scan calls).
- Excludes not_git; skips stale_scan when scanned_ts is None; when a folder is missing,
  suppresses stale git flags (keeping missing and scan_failed only).
- Shows counts inside each flag label with singular/plural grammar (no duplicate count column).
- Orders rows by flag priority (1..10 per PAGES 3.3), then oldest since_ts first, with None
  timestamps sorted last and ties broken by (codebase name, cid).
- Every row links to /c/<cid>/loose.
"""
from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

from codestats import digest, jobs, ui

CSS = """
.home-loose .empty-box {
  flex: 1 1 auto;
  padding: 12px;
}
.hl-list {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.hl-row {
  display: grid;
  grid-template-columns: 8px minmax(0, 1fr) minmax(0, 1.55fr) auto;
  align-items: center;
  gap: 8px;
  height: 30px;
  padding: 0 6px;
  border-bottom: 1px solid var(--line);
  border-radius: 6px;
  font-size: 12.5px;
  color: var(--fg);
  min-width: 0;
  flex: none;
}
.hl-row:last-child {
  border-bottom: 0;
}
.hl-row:hover {
  background: var(--soft);
}
.hl-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: none;
}
.hl-sev-bad {
  background: var(--red);
}
.hl-sev-warn {
  background: var(--amber);
}
.hl-sev-muted {
  background: var(--muted);
}
.hl-name {
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.hl-label {
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.hl-row[data-sev="bad"] .hl-label {
  color: var(--red);
}
.hl-age {
  font-size: 11.5px;
  color: var(--muted);
  white-space: nowrap;
  text-align: right;
  max-width: 88px;
  overflow: hidden;
  text-overflow: ellipsis;
}
"""

_FLAG_ORDER: dict[str, int] = {
    "missing": 1,
    "scan_failed": 2,
    "unpushed": 3,
    "uncommitted": 4,
    "unmerged": 5,
    "worktrees": 6,
    "stashes": 7,
    "no_remote": 8,
    "behind": 9,
    "stale_scan": 10,
}

_FLAG_SEV: dict[str, str] = {
    "missing": "bad",
    "scan_failed": "bad",
    "unpushed": "warn",
    "uncommitted": "warn",
    "unmerged": "warn",
    "worktrees": "warn",
    "stashes": "warn",
    "no_remote": "muted",
    "behind": "muted",
    "stale_scan": "muted",
}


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
        return "1 commit not pushed" if n == 1 else f"{n:,} commits not pushed"
    if kind == "uncommitted":
        return "1 file not committed" if n == 1 else f"{n:,} files not committed"
    if kind == "unmerged":
        return "1 branch not merged" if n == 1 else f"{n:,} branches not merged"
    if kind == "worktrees":
        return "1 extra working folder" if n == 1 else f"{n:,} extra working folders"
    if kind == "stashes":
        return "1 stash" if n == 1 else f"{n:,} stashes"
    if kind == "no_remote":
        return "No copy on GitHub or anywhere else"
    if kind == "behind":
        unit = "commit" if n == 1 else "commits"
        return f"{n:,} {unit} behind (as of the last fetch)"
    if kind == "stale_scan":
        return "Not scanned for 1 day" if n == 1 else f"Not scanned for {n:,} days"
    return kind.replace("_", " ").capitalize()


def _valid_ts(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
        return float(val)
    return None


def _collect_rows(cards: list[dict[str, Any]], now: float | None = None) -> list[tuple[int, str, str, str, float | None, str]]:
    now_ts = time.time() if now is None else float(now)
    job_map: dict[str, Any] = {}
    try:
        all_st = jobs.status_all()
        if isinstance(all_st, dict) and isinstance(all_st.get("jobs"), dict):
            job_map = all_st["jobs"]
    except Exception:
        job_map = {}

    rows: list[tuple[int, str, str, str, float | None, str]] = []
    for card in cards or []:
        if not isinstance(card, dict):
            continue
        cid = str(card.get("cid") or "").strip()
        if not cid:
            continue
        name = str(card.get("name") or cid)
        is_missing = bool(card.get("missing"))
        job_st = job_map.get(cid)
        flags = digest.view_flags(card, job_st, now_ts)
        for item in flags:
            if not isinstance(item, (list, tuple)) or len(item) < 3:
                continue
            kind = str(item[0])
            if kind == "not_git":
                continue
            if is_missing and kind not in ("missing", "scan_failed"):
                continue
            order = _FLAG_ORDER.get(kind, 99)
            label = _flag_label(kind, item[1])
            since = _valid_ts(item[2])
            rows.append((order, cid, name, kind, since, label))

    rows.sort(
        key=lambda r: (
            r[0],
            0 if r[4] is not None else 1,
            r[4] if r[4] is not None else 0.0,
            r[2].lower(),
            r[1],
        )
    )
    return rows


def render(cards: list[dict[str, Any]], since_ts: float) -> str:
    """Render inner HTML for the Home page Loose ends card."""
    del since_ts
    rows = _collect_rows(cards)
    if not rows:
        return ui.empty("No loose ends.")

    parts: list[str] = []
    for _order, cid, name, kind, since, label in rows:
        sev = _FLAG_SEV.get(kind, "muted")
        href = f"/c/{quote(cid, safe='')}/loose"
        age = ui.rel_time(since)
        tip = f"{name} · {label}"
        parts.append(
            f'<a class="hl-row" href="{href}" data-sev="{sev}" title="{ui.esc(tip)}">'
            f'<span class="hl-dot hl-sev-{sev}" aria-hidden="true"></span>'
            f'<span class="hl-name">{ui.esc(name)}</span>'
            f'<span class="hl-label">{ui.esc(label)}</span>'
            f'<span class="hl-age num">{ui.esc(age)}</span>'
            f"</a>"
        )
    return f'<div class="hl-list">{"".join(parts)}</div>'
