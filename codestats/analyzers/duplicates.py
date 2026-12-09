"""Duplicate code block analyzer (CONTRACTS 6.4, R8, R42-R51, W11).

Approved counting rules (R0b, R8, W11-9..13):
- Per file: check raw lines (splitlines(), excluding CR/LF); if any raw line exceeds
  500 characters, skip the file (store [] in perfile-duplicates.json).
- Normalise lines: strip whitespace; drop blank lines and lines starting with the
  language's line-comment prefix from config.LANGS (for Batch 'REM', drop lines
  starting with 'REM ' case-insensitively, exact 'REM', or '::').
- Window: 6 consecutive normalised lines whose stripped character lengths sum to at
  least 60 (no newlines). Hash each window deterministically (8-byte blake2b hex)
  and persist [[norm_idx, orig_line, digest], ...] via ctx.per_file().
- "hashes" is omitted from duplicates.json (kept only in perfile-duplicates.json).
- Block: longest run of consecutive matching windows (norm_idx increments by 1 in
  both places; lines = windows + 5). Within one file, places must not overlap
  (idx_a + lines <= idx_b; self-overlapping periodic stretches split into non-
  overlapping chunks of at most idx_b - idx_a lines).
- Boilerplate guard: skip window hashes appearing in more than 200 places when
  enumerating pairwise blocks.
- by_file[path]: unique normalised lines in path covered by any detected block
  (computed over all blocks before the top-100 cap), storing only entries > 0.
- dup_lines: sum(by_file.values()).
- blocks: top 100 longest, sorted by (-lines, path_a, line_a, path_b, line_b), with
  (path_a, line_a) before (path_b, line_b) using 1-based original line numbers.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path
from typing import Any

from codestats.config import LANGS

NAME = "duplicates"
VERSION = 1

WINDOW_LINES = 6
MIN_WINDOW_CHARS = 60
MAX_RAW_LINE_LEN = 500
MAX_HASH_OCCURRENCES = 200
MAX_BLOCKS = 100


def _is_line_comment(stripped: str, line_c: str | None) -> bool:
    if not line_c:
        return False
    if line_c == "REM":
        up = stripped.upper()
        return up.startswith("REM ") or up == "REM" or stripped.startswith("::")
    return stripped.startswith(line_c)


def _file_windows(path: str, text: str) -> list[list[Any]]:
    """Extract [[norm_idx, orig_line, digest], ...] for one code-language file."""
    raw_lines = text.splitlines()
    for raw in raw_lines:
        if len(raw) > MAX_RAW_LINE_LEN:
            return []

    lang_entry = LANGS.get(Path(path).suffix.lower())
    line_c = lang_entry[1] if lang_entry else None

    norm: list[tuple[int, str]] = []
    for lineno, raw in enumerate(raw_lines, 1):
        s = raw.strip()
        if not s or _is_line_comment(s, line_c):
            continue
        norm.append((lineno, s))

    n = len(norm)
    if n < WINDOW_LINES:
        return []

    lengths = [len(s) for _, s in norm]
    win_chars = sum(lengths[:WINDOW_LINES])
    windows: list[list[Any]] = []

    for idx in range(n - WINDOW_LINES + 1):
        if idx > 0:
            win_chars += lengths[idx + WINDOW_LINES - 1] - lengths[idx - 1]
        if win_chars >= MIN_WINDOW_CHARS:
            payload = "\n".join(norm[idx + k][1] for k in range(WINDOW_LINES))
            digest = hashlib.blake2b(payload.encode("utf-8"), digest_size=8).hexdigest()
            windows.append([idx, norm[idx][0], digest])

    return windows


def _union_length(intervals: list[tuple[int, int]]) -> int:
    """Return the total count of unique integer indices covered by [start, end) intervals."""
    if not intervals:
        return 0
    intervals.sort()
    total = 0
    cur_s, cur_e = intervals[0]
    for s, e in intervals[1:]:
        if s <= cur_e:
            if e > cur_e:
                cur_e = e
        else:
            total += cur_e - cur_s
            cur_s, cur_e = s, e
    total += cur_e - cur_s
    return total


def analyze(ctx: Any) -> dict[str, Any]:
    per_file_data = ctx.per_file(NAME, VERSION, _file_windows)

    win_by_file: dict[str, dict[int, tuple[int, str]]] = {}
    by_hash: dict[str, list[tuple[str, int, int]]] = defaultdict(list)

    for path in sorted(per_file_data):
        entries = per_file_data[path]
        if not isinstance(entries, list) or not entries:
            continue
        wmap: dict[int, tuple[int, str]] = {}
        for item in entries:
            if not isinstance(item, (list, tuple)) or len(item) < 3:
                continue
            norm_idx = int(item[0])
            orig_line = int(item[1])
            digest = str(item[2])
            wmap[norm_idx] = (orig_line, digest)
            by_hash[digest].append((path, norm_idx, orig_line))
        if wmap:
            win_by_file[path] = wmap

    all_blocks: list[list[Any]] = []
    intervals_by_file: dict[str, list[tuple[int, int]]] = defaultdict(list)

    def _record_block(
        path_a: str,
        idx_a: int,
        line_a: int,
        path_b: str,
        idx_b: int,
        line_b: int,
        lines: int,
    ) -> None:
        all_blocks.append([path_a, line_a, path_b, line_b, lines])
        intervals_by_file[path_a].append((idx_a, idx_a + lines))
        intervals_by_file[path_b].append((idx_b, idx_b + lines))

    active_hashes = {
        h for h, locs in by_hash.items() if 2 <= len(locs) <= MAX_HASH_OCCURRENCES
    }

    for digest in active_hashes:
        locs = by_hash[digest]
        m = len(locs)
        for i in range(m):
            path_a, idx_a, line_a = locs[i]
            win_a = win_by_file[path_a]
            prev_a = win_a.get(idx_a - 1)
            for j in range(i + 1, m):
                path_b, idx_b, line_b = locs[j]
                same_file = path_a == path_b
                if same_file and (idx_b - idx_a) < WINDOW_LINES:
                    continue

                win_b = win_by_file[path_b]
                if prev_a is not None:
                    prev_b = win_b.get(idx_b - 1)
                    if prev_b is not None and prev_a[1] == prev_b[1] and prev_a[1] in active_hashes:
                        continue

                # If preceded by matching windows skipped due to the occurrence cap, walk back to full start.
                start_a, start_b = idx_a, idx_b
                while True:
                    pa_prev = win_a.get(start_a - 1)
                    pb_prev = win_b.get(start_b - 1)
                    if (
                        pa_prev is None
                        or pb_prev is None
                        or pa_prev[1] != pb_prev[1]
                        or pa_prev[1] in active_hashes
                    ):
                        break
                    start_a -= 1
                    start_b -= 1
                sline_a = win_a[start_a][0]
                sline_b = win_b[start_b][0]

                w = (idx_a - start_a) + 1
                while True:
                    na = win_a.get(start_a + w)
                    nb = win_b.get(start_b + w)
                    if na is None or nb is None or na[1] != nb[1]:
                        break
                    w += 1

                if not same_file:
                    _record_block(path_a, start_a, sline_a, path_b, start_b, sline_b, w + WINDOW_LINES - 1)
                else:
                    dist = start_b - start_a
                    if w + WINDOW_LINES - 1 <= dist:
                        _record_block(path_a, start_a, sline_a, path_b, start_b, sline_b, w + WINDOW_LINES - 1)
                    else:
                        max_w = dist - (WINDOW_LINES - 1)
                        pos = start_a
                        end = start_a + w
                        last_pos = -1
                        last_end_w = -1
                        while pos + max_w <= end:
                            pa = win_a[pos][0]
                            pb = win_b[pos + dist][0]
                            _record_block(path_a, pos, pa, path_b, pos + dist, pb, dist)
                            last_pos = pos
                            last_end_w = pos + max_w
                            pos += dist
                        if pos < end:
                            rem = end - pos
                            pa = win_a[pos][0]
                            pb = win_b[pos + dist][0]
                            _record_block(
                                path_a, pos, pa, path_b, pos + dist, pb, rem + WINDOW_LINES - 1
                            )
                        elif last_end_w < end:
                            tail_pos = end - max_w
                            if tail_pos > last_pos:
                                pa = win_a[tail_pos][0]
                                pb = win_b[tail_pos + dist][0]
                                _record_block(path_a, tail_pos, pa, path_b, tail_pos + dist, pb, dist)

    by_file: dict[str, int] = {}
    for path in sorted(intervals_by_file):
        cnt = _union_length(intervals_by_file[path])
        if cnt > 0:
            by_file[path] = cnt

    dup_lines = sum(by_file.values())
    all_blocks.sort(key=lambda b: (-b[4], b[0], b[1], b[2], b[3]))

    return {
        "blocks": all_blocks[:MAX_BLOCKS],
        "by_file": by_file,
        "dup_lines": dup_lines,
    }
