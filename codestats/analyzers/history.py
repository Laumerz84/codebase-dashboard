"""Commit history analyzer (CONTRACTS 6.1, R0b, R8, R42-R51).

Counting rules:
- W08-6: `added`, `removed`, and `nfiles` in `people` and `recent` sum every entry in
  `commit["files"]` (including non-code, deleted, and binary files; binary files add 0 lines
  and count in `nfiles`; merge commits with `files == []` contribute 0, 0, 0).
- W08-7: When `ctx.commits` is empty (non-git folder or zero commits), `totals` is
  `{"commits": 0, "ai_commits": 0, "first_ts": None, "last_ts": None}` and all other
  collections are empty.
- W08-8: `helpers` omits empty `helper` (`""`), includes all non-empty co-author names
  (both AI and human), and sorts by `(-commits, helper)`. `people` sorts by
  `(-commits, author)`. Both `people` and `helpers` are uncapped.
- W08-9: `days` and `ai_days` cover all commits in `ctx.commits` using local-time
  `YYYY-MM-DD` keys (CONTRACTS 0.1) as sparse dicts (omitting 0-count days).
- W08-10: `recent` takes `reversed(ctx.commits)[:500]` (preserving git order even for
  same-second or clock-skewed commits); `totals["first_ts"]` and `totals["last_ts"]`
  use `min(ts)` and `max(ts)` across `ctx.commits`.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any

NAME = "history"
VERSION = 1
RECENT_MAX = 500


def _local_day(ts: int) -> str:
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    except (OSError, ValueError, OverflowError):
        return "1970-01-01"


def analyze(ctx: Any) -> dict[str, Any]:
    """Aggregate commit history from `ctx.commits` (oldest first) into CONTRACTS 6.1 shape."""
    commits = ctx.commits or []
    n_commits = len(commits)
    if n_commits == 0:
        return {
            "days": {},
            "ai_days": {},
            "people": [],
            "helpers": [],
            "recent": [],
            "totals": {
                "commits": 0,
                "ai_commits": 0,
                "first_ts": None,
                "last_ts": None,
            },
        }

    days: Counter[str] = Counter()
    ai_days: Counter[str] = Counter()
    # author -> [commits, ai_commits, added, removed]
    people: dict[str, list[int]] = {}
    helpers: Counter[str] = Counter()
    recent: list[dict[str, Any]] = []

    ai_total = 0
    first_ts: int | None = None
    last_ts: int | None = None
    recent_start = max(0, n_commits - RECENT_MAX)

    for idx, c in enumerate(commits):
        ts = int(c.get("ts", 0))
        if first_ts is None or ts < first_ts:
            first_ts = ts
        if last_ts is None or ts > last_ts:
            last_ts = ts

        day = _local_day(ts)
        days[day] += 1

        ai = bool(c.get("ai", False))
        if ai:
            ai_total += 1
            ai_days[day] += 1

        files = c.get("files") or ()
        added = 0
        removed = 0
        for entry in files:
            added += int(entry[0])
            removed += int(entry[1])
        nfiles = len(files)

        author = str(c.get("author", ""))
        row = people.get(author)
        if row is None:
            people[author] = [1, 1 if ai else 0, added, removed]
        else:
            row[0] += 1
            if ai:
                row[1] += 1
            row[2] += added
            row[3] += removed

        helper = str(c.get("helper", ""))
        if helper:
            helpers[helper] += 1

        if idx >= recent_start:
            recent.append({
                "h": str(c.get("h", "")),
                "ts": ts,
                "author": author,
                "helper": helper,
                "ai": ai,
                "subject": str(c.get("subject", "")),
                "added": added,
                "removed": removed,
                "nfiles": nfiles,
            })

    recent.reverse()

    people_list = [
        [author, vals[0], vals[1], vals[2], vals[3]]
        for author, vals in sorted(people.items(), key=lambda kv: (-kv[1][0], kv[0]))
    ]
    helpers_list = [
        [helper, count]
        for helper, count in sorted(helpers.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    return {
        "days": dict(sorted(days.items())),
        "ai_days": dict(sorted(ai_days.items())),
        "people": people_list,
        "helpers": helpers_list,
        "recent": recent,
        "totals": {
            "commits": n_commits,
            "ai_commits": ai_total,
            "first_ts": first_ts,
            "last_ts": last_ts,
        },
    }
