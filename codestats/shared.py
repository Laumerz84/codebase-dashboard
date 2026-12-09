"""Cross-codebase shared code detection (CONTRACTS 7, R8, R28, W11-12).

Approved counting rules (R0b, R8, W11-12):
- Iterates store.load_recent() (deduplicated by cid), skipping missing folders and
  unscanned codebases.
- Reads saved window hashes through context.load_per_file(cid, "duplicates", version=1).
- Skips any file whose path contains a folder named vendor, third_party, node_modules,
  or static (case-insensitive on folder components, excluding the filename).
- A shared block is a maximal run of consecutive matching windows (norm_idx increments
  by 1) present in two or more distinct codebases, at least 10 lines (>= 5 consecutive
  windows, since lines = windows + 5).
- Keeps every maximal cross-codebase group (lines, where) not wholly covered (every
  place's [idx, idx + lines) span contained in a matching file span of a single longer
  or larger-where accepted block).
- Output: {"at": ts, "blocks": [{"lines": n, "where": [[cid, path, line], ...]}, ...]},
  saved globally via store.save_global("shared", ...).
- Each block's where is sorted by (cid, path, line). Top 200 blocks sorted by
  (-lines, -len(where), where[0]).
"""
from __future__ import annotations

import hashlib
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from codestats import context, store
from codestats.analyzers.duplicates import NAME as DUP_NAME
from codestats.analyzers.duplicates import VERSION as DUP_VERSION
from codestats.analyzers.duplicates import WINDOW_LINES

SKIP_FOLDERS = frozenset({"vendor", "third_party", "node_modules", "static"})
MIN_SHARED_LINES = 10
MIN_SHARED_WINDOWS = MIN_SHARED_LINES - (WINDOW_LINES - 1)  # 5 consecutive windows
MAX_SEED_OCCURRENCES = 200
MAX_SHARED_BLOCKS = 200


def _skip_path(rel: str) -> bool:
    parts = rel.replace("\\", "/").split("/")[:-1]
    return any(p.lower() in SKIP_FOLDERS for p in parts)


def _dir_exists(root: str) -> bool:
    try:
        return Path(root).is_dir()
    except OSError:
        return False


def rebuild() -> dict[str, Any]:
    # 1. Load per-file window hashes for all existing, scanned recent codebases.
    win_by_file: dict[tuple[str, str], dict[int, tuple[int, str]]] = {}
    sorted_entries_by_file: dict[tuple[str, str], list[tuple[int, int, str]]] = {}
    cids_per_hash: dict[str, set[str]] = defaultdict(set)

    seen_cids: set[str] = set()
    for root in store.load_recent():
        cid = store.codebase_id(root)
        if cid in seen_cids:
            continue
        seen_cids.add(cid)
        if not _dir_exists(root):
            continue
        pf = context.load_per_file(cid, DUP_NAME, version=DUP_VERSION)
        if not pf:
            continue
        for raw_path in sorted(pf):
            rel = str(raw_path).replace("\\", "/")
            if _skip_path(rel):
                continue
            raw_list = pf[raw_path]
            if not isinstance(raw_list, list) or len(raw_list) < MIN_SHARED_WINDOWS:
                continue
            entries: list[tuple[int, int, str]] = []
            wmap: dict[int, tuple[int, str]] = {}
            for item in raw_list:
                if not isinstance(item, (list, tuple)) or len(item) < 3:
                    continue
                norm_idx = int(item[0])
                orig_line = int(item[1])
                digest = str(item[2])
                entries.append((norm_idx, orig_line, digest))
                wmap[norm_idx] = (orig_line, digest)
                cids_per_hash[digest].add(cid)
            if len(entries) >= MIN_SHARED_WINDOWS:
                entries.sort(key=lambda e: e[0])
                key = (cid, rel)
                win_by_file[key] = wmap
                sorted_entries_by_file[key] = entries

    # 2. Keep only hashes appearing in >= 2 codebases, then index 5-window seeds.
    cross_hashes = {h for h, cids in cids_per_hash.items() if len(cids) >= 2}
    by_seed: dict[str, list[tuple[str, str, int, int]]] = defaultdict(list)

    for (cid, rel), entries in sorted_entries_by_file.items():
        # Split into maximal contiguous stretches of cross_hashes with norm_idx step == 1.
        run: list[tuple[int, int, str]] = []
        for entry in entries:
            norm_idx, _, digest = entry
            if digest not in cross_hashes:
                run.clear()
                continue
            if run and norm_idx != run[-1][0] + 1:
                run = [entry]
            else:
                run.append(entry)
            if len(run) >= MIN_SHARED_WINDOWS:
                start_i = len(run) - MIN_SHARED_WINDOWS
                seed_digests = "|".join(run[start_i + k][2] for k in range(MIN_SHARED_WINDOWS))
                seed_key = hashlib.blake2b(seed_digests.encode("ascii"), digest_size=8).hexdigest()
                by_seed[seed_key].append((cid, rel, run[start_i][0], run[start_i][1]))

    active_seeds: dict[str, list[tuple[str, str, int, int]]] = {}
    for seed_key, locs in by_seed.items():
        if len(locs) > MAX_SEED_OCCURRENCES:
            continue
        if len({loc[0] for loc in locs}) >= 2:
            locs.sort()
            active_seeds[seed_key] = locs

    # 3. Extend maximal runs between pairs from different codebases and group by exact sequence.
    # groups[(lines, seq_digest)] -> set of (cid, path, norm_idx, orig_line)
    groups: dict[tuple[int, str], set[tuple[str, str, int, int]]] = defaultdict(set)

    for locs in active_seeds.values():
        m = len(locs)
        for i in range(m):
            cid_a, path_a, idx_a, line_a = locs[i]
            win_a = win_by_file[(cid_a, path_a)]
            prev_a = win_a.get(idx_a - 1)
            for j in range(i + 1, m):
                cid_b, path_b, idx_b, line_b = locs[j]
                if cid_a == cid_b:
                    continue
                win_b = win_by_file[(cid_b, path_b)]
                if prev_a is not None:
                    prev_b = win_b.get(idx_b - 1)
                    if prev_b is not None and prev_a[1] == prev_b[1]:
                        continue

                w = MIN_SHARED_WINDOWS
                while True:
                    na = win_a.get(idx_a + w)
                    nb = win_b.get(idx_b + w)
                    if na is None or nb is None or na[1] != nb[1]:
                        break
                    w += 1

                lines = w + WINDOW_LINES - 1
                seq_str = "|".join(win_a[idx_a + k][1] for k in range(w))
                seq_digest = hashlib.blake2b(seq_str.encode("ascii"), digest_size=12).hexdigest()
                grp = groups[(lines, seq_digest)]
                grp.add((cid_a, path_a, idx_a, line_a))
                grp.add((cid_b, path_b, idx_b, line_b))

    # 4. Sort candidates and drop any group wholly covered by an already-accepted block.
    candidates: list[tuple[int, list[tuple[str, str, int, int]], list[list[Any]]]] = []
    for (lines, _), places_set in groups.items():
        if len({p[0] for p in places_set}) < 2:
            continue
        places = sorted(places_set, key=lambda p: (p[0], p[1], p[3], p[2]))
        where = [[cid, path, orig_line] for cid, path, _, orig_line in places]
        candidates.append((lines, places, where))

    candidates.sort(key=lambda c: (-c[0], -len(c[2]), c[2][0]))

    accepted_blocks: list[dict[str, Any]] = []
    accepted_spans: list[tuple[int, dict[tuple[str, str], list[int]]]] = []

    for lines, places, where in candidates:
        covered = False
        for acc_lines, acc_by_file in accepted_spans:
            if acc_lines < lines:
                continue
            all_in = True
            for cid, path, idx, _ in places:
                starts = acc_by_file.get((cid, path))
                if not starts or not any(s <= idx and idx + lines <= s + acc_lines for s in starts):
                    all_in = False
                    break
            if all_in:
                covered = True
                break
        if covered:
            continue

        by_file_starts: dict[tuple[str, str], list[int]] = defaultdict(list)
        for cid, path, idx, _ in places:
            by_file_starts[(cid, path)].append(idx)
        accepted_spans.append((lines, by_file_starts))
        accepted_blocks.append({"lines": lines, "where": where})
        if len(accepted_blocks) >= MAX_SHARED_BLOCKS:
            break

    doc = {"at": time.time(), "blocks": accepted_blocks}
    store.save_global("shared", doc)
    return doc
