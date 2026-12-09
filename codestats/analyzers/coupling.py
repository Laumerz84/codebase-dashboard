"""Coupling (changes together) analyzer (CONTRACTS 6.3, R0b, R42-R51).

Approved counting rules (W10-6, W10-7, W10-8):
- Current files are code-language file paths present in ctx.core["files"] (CONTRACTS 6 intro),
  normalized to forward slashes.
- Commit window: commits with ts >= ctx.now - 365 * 86400, sliced to at most the newest 3,000
  (ctx.commits is oldest-first) before applying the per-commit file-count filter.
- Per commit in the window, deduplicate paths in commit["files"] and intersect with current files.
  Commits touching > 30 current files are skipped for both n(x) and together(a, b).
- n(x) counts commits in the window touching 1..30 current files that contain x (1-file commits
  count toward n(x) so solo edits lower strength).
- together(a, b) (with a < b) counts commits in the window touching 2..30 current files that
  contain both a and b.
- Qualifying pairs have together >= 3 and exact strength = together / min(n(a), n(b)) >= 0.5
  (checked as together * 2 >= min(n(a), n(b))).
- pairs: top 100 qualifying pairs sorted by exact (-together, -strength, a, b), emitted as
  [a, b, together, round(strength, 2)].
- by_file: built from all qualifying pairs before capping pairs to 100; each file with at least
  one qualifying partner holds up to 5 entries [other, together, round(strength, 2)] sorted by
  exact (-together, -strength, other). Files with no qualifying pairs are omitted.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

NAME = "coupling"
VERSION = 1

_WINDOW_SECONDS = 365 * 86400
_MAX_COMMITS = 3000
_MAX_FILES_PER_COMMIT = 30
_MIN_TOGETHER = 3
_MAX_PAIRS = 100
_MAX_BY_FILE = 5


def analyze(ctx: Any) -> dict[str, Any]:
    """Compute files that frequently change together over the last 365 days."""
    current_files = {
        str(row[0]).replace("\\", "/")
        for row in (ctx.core.get("files") or [])
        if isinstance(row, (list, tuple)) and row
    }
    commits = ctx.commits or []
    if not current_files or not commits:
        return {"pairs": [], "by_file": {}}

    cutoff = ctx.now - _WINDOW_SECONDS
    window = [c for c in commits if (c.get("ts") or 0) >= cutoff][-_MAX_COMMITS:]

    file_counts: dict[str, int] = defaultdict(int)
    pair_counts: dict[tuple[str, str], int] = defaultdict(int)

    for commit in window:
        raw_files = commit.get("files") or []
        if not raw_files:
            continue
        touched: set[str] = set()
        for entry in raw_files:
            if isinstance(entry, (list, tuple)) and len(entry) >= 3:
                path = str(entry[2]).replace("\\", "/")
                if path in current_files:
                    touched.add(path)
        n_touched = len(touched)
        if n_touched == 0 or n_touched > _MAX_FILES_PER_COMMIT:
            continue
        for path in touched:
            file_counts[path] += 1
        if n_touched >= 2:
            ordered = sorted(touched)
            for i in range(n_touched - 1):
                a = ordered[i]
                for j in range(i + 1, n_touched):
                    pair_counts[(a, ordered[j])] += 1

    # Qualifying pairs: (together, min_n, a, b, rounded_strength)
    # For fixed together > 0, smaller min_n is strictly equivalent to larger exact strength = together / min_n.
    qualifying: list[tuple[int, int, str, str, float]] = []
    by_file_raw: dict[str, list[tuple[int, int, str, float]]] = defaultdict(list)

    for (a, b), together in pair_counts.items():
        if together < _MIN_TOGETHER:
            continue
        min_n = min(file_counts[a], file_counts[b])
        if together * 2 < min_n:
            continue
        strength_rounded = round(together / min_n, 2)
        qualifying.append((together, min_n, a, b, strength_rounded))
        by_file_raw[a].append((together, min_n, b, strength_rounded))
        by_file_raw[b].append((together, min_n, a, strength_rounded))

    qualifying.sort(key=lambda item: (-item[0], item[1], item[2], item[3]))
    pairs = [
        [a, b, together, strength_rounded]
        for together, _min_n, a, b, strength_rounded in qualifying[:_MAX_PAIRS]
    ]

    by_file: dict[str, list[list[Any]]] = {}
    for path in sorted(by_file_raw):
        entries = by_file_raw[path]
        entries.sort(key=lambda item: (-item[0], item[1], item[2]))
        by_file[path] = [
            [other, together, strength_rounded]
            for together, _min_n, other, strength_rounded in entries[:_MAX_BY_FILE]
        ]

    return {"pairs": pairs, "by_file": by_file}
