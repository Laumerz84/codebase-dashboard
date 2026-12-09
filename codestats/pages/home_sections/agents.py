"""Home page Agents section: Working now + Since you last looked (PAGES 3.2, R4, R21, R24, R28, R53-R54).

Display rules:
- W24-1: Reads saved commit history via store.load_analysis(cid, "history") only for scanned git
  codebases whose card.last_ts > since_ts (skipping unscanned, missing, and non-git cards).
- W24-14: Server renders <div id="working-now" data-live-ticks="0"> empty inside a fixed-height
  scroll box; static/live.js populates it from /api/live and sets "Nothing is being edited right now."
  when no codebase is active, guaranteeing zero layout shift.
- W24-16: "Since you last looked" shows header "since <rel_time(since_ts)>" (or "first visit" with
  empty state when since_ts is missing/<=0), sorts matching codebases by (-commits, name.lower()),
  shows author and helper badges capped at 3 most-frequent plus "+N", and links rows to /c/<cid>/activity.
"""
from __future__ import annotations

from collections import Counter
from urllib.parse import quote

from codestats import store, ui

MAX_WHO_BADGES = 3
MAX_SUBJECT_LEN = 200

CSS = """
.home-agents .card-body {
  overflow: hidden;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.ag-part {
  display: flex;
  flex-direction: column;
  min-height: 0;
  min-width: 0;
}
.ag-part-live {
  flex: 0 0 120px;
  height: 120px;
}
.ag-part-since {
  flex: 1 1 auto;
  border-top: 1px solid var(--line);
  margin-top: 8px;
  padding-top: 8px;
}
.ag-subhead {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  height: 18px;
  line-height: 18px;
  margin-bottom: 4px;
  flex: none;
  min-width: 0;
}
.ag-sub-title {
  font-size: 11.5px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--muted);
  white-space: nowrap;
}
.ag-sub-meta {
  font-size: 11.5px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}
.ag-live-list {
  height: 98px;
  flex: 0 0 98px;
  overflow-y: auto;
  overflow-x: hidden;
  scrollbar-gutter: stable;
  contain: layout;
  min-width: 0;
}
.ag-since-list {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  scrollbar-gutter: stable;
  min-width: 0;
}
.ag-empty {
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  text-align: center;
  color: var(--muted);
  font-size: 12.5px;
  padding: 0 8px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ag-live-row {
  display: grid;
  grid-template-columns: 8px minmax(0, 1fr) 156px 72px;
  align-items: center;
  gap: 8px;
  height: 28px;
  padding: 0 6px;
  border-radius: 6px;
  color: var(--fg);
  font-size: 12.5px;
  text-decoration: none;
  min-width: 0;
}
.ag-live-row:hover {
  background: var(--soft);
}
.ag-live-name {
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.ag-live-meta {
  color: var(--muted);
  font-size: 11.5px;
  text-align: right;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.ag-live-age {
  color: var(--muted);
  font-size: 11.5px;
  text-align: right;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.ag-since-row {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 2px;
  height: 44px;
  padding: 4px 6px;
  border-radius: 6px;
  color: var(--fg);
  text-decoration: none;
  min-width: 0;
}
.ag-since-row:hover {
  background: var(--soft);
}
.ag-s-top {
  display: flex;
  align-items: baseline;
  gap: 8px;
  height: 18px;
  line-height: 18px;
  min-width: 0;
}
.ag-s-name {
  font-weight: 600;
  font-size: 12.5px;
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ag-s-commits {
  font-size: 11.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  flex: none;
}
.ag-s-diff {
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  flex: none;
  display: inline-flex;
  gap: 4px;
}
.ag-add {
  color: var(--green);
  font-weight: 600;
}
.ag-del {
  color: var(--red);
  font-weight: 600;
}
.ag-s-bot {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 18px;
  line-height: 18px;
  min-width: 0;
}
.ag-s-who {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: 0 1 auto;
  max-width: 58%;
  overflow: hidden;
  white-space: nowrap;
}
.home-agents .who {
  max-width: 108px;
  font-size: 11px;
  padding: 0 6px;
  height: 17px;
  line-height: 17px;
  flex: none;
}
.ag-more {
  font-size: 11px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  flex: none;
}
.ag-s-subj {
  flex: 1 1 auto;
  min-width: 0;
  font-size: 12px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
@media (max-width: 760px) {
  .ag-live-row {
    grid-template-columns: 8px minmax(0, 1fr) 112px 58px;
    gap: 6px;
  }
  .home-agents .who {
    max-width: 84px;
  }
}
"""


def _clean_text(text: object, limit: int = MAX_SUBJECT_LEN) -> str:
    s = " ".join(str(text or "").split())
    if len(s) > limit:
        return s[: limit - 1] + "…"
    return s


def _collect_since_rows(cards: list[dict], since_ts: float) -> list[dict]:
    rows: list[dict] = []
    for card in cards or ():
        if not isinstance(card, dict):
            continue
        cid = str(card.get("cid") or "")
        if not cid or card.get("scanned_ts") is None or card.get("missing") or not card.get("is_git"):
            continue
        last_ts = card.get("last_ts")
        if last_ts is not None:
            try:
                if float(last_ts) <= since_ts:
                    continue
            except (TypeError, ValueError):
                pass

        hist = store.load_analysis(cid, "history")
        if not isinstance(hist, dict):
            continue
        recent = hist.get("recent")
        if not isinstance(recent, list) or not recent:
            continue

        count = 0
        added = 0
        removed = 0
        newest_subject = ""
        who_counts: Counter[tuple[str, bool]] = Counter()

        for commit in recent:
            if not isinstance(commit, dict):
                continue
            try:
                ts = float(commit.get("ts") or 0)
            except (TypeError, ValueError):
                continue
            if ts <= since_ts:
                continue

            if count == 0:
                newest_subject = _clean_text(commit.get("subject"))
            count += 1
            try:
                added += int(commit.get("added") or 0)
            except (TypeError, ValueError):
                pass
            try:
                removed += int(commit.get("removed") or 0)
            except (TypeError, ValueError):
                pass

            author = _clean_text(commit.get("author"), 80)
            if author:
                who_counts[(author, False)] += 1
            helper = _clean_text(commit.get("helper"), 80)
            if helper:
                who_counts[(helper, bool(commit.get("ai")))] += 1

        if count <= 0:
            continue

        who_sorted = sorted(
            who_counts.items(),
            key=lambda kv: (-kv[1], not kv[0][1], kv[0][0].lower()),
        )
        rows.append({
            "cid": cid,
            "name": _clean_text(card.get("name") or cid, 120),
            "count": count,
            "added": added,
            "removed": removed,
            "who": [item for item, _ in who_sorted],
            "subject": newest_subject,
        })

    rows.sort(key=lambda r: (-r["count"], r["name"].lower(), r["cid"]))
    return rows


def _render_since_row(row: dict) -> str:
    href = f"/c/{quote(row['cid'], safe='')}/activity"
    count = row["count"]
    commits_label = "1 commit" if count == 1 else f"{ui.compact(count)} commits"
    diff_html = (
        f'<span class="ag-s-diff">'
        f'<span class="ag-add">+{ui.compact(row["added"])}</span>'
        f'<span class="ag-del">−{ui.compact(row["removed"])}</span>'
        f"</span>"
    )

    who_all = row["who"]
    shown = who_all[:MAX_WHO_BADGES]
    extra = len(who_all) - len(shown)
    badges = "".join(ui.who_badge(name, is_ai) for name, is_ai in shown)
    if extra > 0:
        badges += f'<span class="ag-more">+{extra}</span>'

    subj = row["subject"]
    subj_html = f'<span class="ag-s-subj" title="{ui.esc(subj)}">{ui.esc(subj)}</span>' if subj else ""

    return (
        f'<a class="ag-since-row" href="{href}">'
        f'<div class="ag-s-top">'
        f'<span class="ag-s-name" title="{ui.esc(row["name"])}">{ui.esc(row["name"])}</span>'
        f'<span class="ag-s-commits">{ui.esc(commits_label)}</span>'
        f"{diff_html}"
        f"</div>"
        f'<div class="ag-s-bot">'
        f'<span class="ag-s-who">{badges}</span>'
        f"{subj_html}"
        f"</div>"
        f"</a>"
    )


def render(cards: list[dict], since_ts: float | None) -> str:
    """Render inner HTML for the Home Agents card (Working now + Since you last looked)."""
    valid_since = False
    since_val = 0.0
    if since_ts is not None:
        try:
            since_val = float(since_ts)
            valid_since = since_val > 0
        except (TypeError, ValueError):
            valid_since = False

    if valid_since:
        since_meta = f"since {ui.rel_time(since_val)}"
        rows = _collect_since_rows(cards, since_val)
    else:
        since_meta = "first visit"
        rows = []

    if rows:
        since_inner = "".join(_render_since_row(r) for r in rows)
    else:
        since_inner = '<div class="ag-empty">No commits since your last visit.</div>'

    return (
        '<div class="ag-part ag-part-live">'
        '<div class="ag-subhead">'
        '<span class="ag-sub-title">Working now</span>'
        "</div>"
        '<div id="working-now" class="ag-live-list" data-live-ticks="0"></div>'
        "</div>"
        '<div class="ag-part ag-part-since">'
        '<div class="ag-subhead">'
        '<span class="ag-sub-title">Since you last looked</span>'
        f'<span class="ag-sub-meta">{ui.esc(since_meta)}</span>'
        "</div>"
        f'<div class="ag-since-list">{since_inner}</div>'
        "</div>"
    )
