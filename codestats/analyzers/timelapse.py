"""Codebase time-lapse analyzer (CONTRACTS 6.8, R5, R41, R42-R51, W15).

Counting and frame rules (R0b / R5 / W15-6..W15-9):
- Replays `ctx.commits` oldest to newest; returns `{"frames": []}` when `ctx.commits` is empty.
- Tracks physical lines (`added - removed` from `--numstat`, not comment/blank-stripped LOC) per
  forward-slash relative path for code-language extensions (`ext` in `config.LANGS` whose language
  is not in `config.NOT_CODE`), skipping any path with a parent directory in `config.SKIP_DIRS`.
- Renames (`commit.get("renames")`, R5) move counts from `old_path` to `new_path` before applying
  that commit's `files` deltas (snapshot-popped so swaps/chains in one commit do not clobber each
  other). Code -> non-code (or skipped-dir) renames drop `old_path`; non-code -> code renames start
  from 0 plus commit `added` without reading git blobs.
- Any path whose line count reaches `<= 0` is dropped.
- Frame sampling: all commits when `N <= 120`; when `N > 120`, 120 frames at indices
  `[round(i * (N - 1) / 119) for i in range(120)]` (strictly increasing, always includes first and
  last commit).
- Each frame is `{"ts", "h", "n", "total", "set", "del"}` where `n` is 1-based (`1..N`, so the
  last frame's `n` equals `N`), `total` is `sum(lines.values())`, frame 0 has the full sorted
  snapshot in `set` and `del == []`, and later frames hold only sorted `set` additions/changes and
  sorted `del` removals relative to the previous emitted frame.
"""
from __future__ import annotations

from typing import Any

from codestats.config import LANGS, NOT_CODE, SKIP_DIRS

NAME = "timelapse"
VERSION = 1
MAX_FRAMES = 120

_CODE_EXTS = frozenset(ext for ext, (lang, _, _) in LANGS.items() if lang not in NOT_CODE)


def _norm(path: str) -> str:
    return str(path).replace("\\", "/")


def _is_tracked(path: str) -> bool:
    parts = path.split("/")
    if len(parts) > 1 and any(d in SKIP_DIRS for d in parts[:-1]):
        return False
    name = parts[-1]
    dot = name.rfind(".")
    if dot <= 0:
        return False
    return name[dot:].lower() in _CODE_EXTS


def _sample_indices(count: int) -> set[int]:
    if count <= MAX_FRAMES:
        return set(range(count))
    return {round(i * (count - 1) / (MAX_FRAMES - 1)) for i in range(MAX_FRAMES)}


def analyze(ctx: Any) -> dict[str, Any]:
    """Replay commit history into at most 120 diff-encoded frames."""
    commits = ctx.commits or []
    total_commits = len(commits)
    if total_commits == 0:
        return {"frames": []}

    selected = _sample_indices(total_commits)
    lines: dict[str, int] = {}
    prev_state: dict[str, int] | None = None
    frames: list[dict[str, Any]] = []

    for idx, commit in enumerate(commits):
        renames = commit.get("renames") or ()
        if renames:
            moved: dict[str, int] = {}
            for pair in renames:
                if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                    continue
                old_p = _norm(pair[0])
                new_p = _norm(pair[1])
                prev_count = lines.pop(old_p, 0)
                if prev_count > 0 and _is_tracked(new_p):
                    moved[new_p] = moved.get(new_p, 0) + prev_count
            for new_p, count in moved.items():
                lines[new_p] = count

        for entry in commit.get("files") or ():
            if not isinstance(entry, (list, tuple)) or len(entry) < 3:
                continue
            path = _norm(entry[2])
            if not _is_tracked(path):
                continue
            new_count = lines.get(path, 0) + int(entry[0]) - int(entry[1])
            if new_count > 0:
                lines[path] = new_count
            else:
                lines.pop(path, None)

        if idx not in selected:
            continue

        if prev_state is None:
            frame_set = {p: lines[p] for p in sorted(lines)}
            frame_del: list[str] = []
        else:
            frame_set = {p: lines[p] for p in sorted(lines) if prev_state.get(p) != lines[p]}
            frame_del = sorted(p for p in prev_state if p not in lines)

        frames.append({
            "ts": int(commit.get("ts") or 0),
            "h": str(commit.get("h") or ""),
            "n": idx + 1,
            "total": sum(lines.values()),
            "set": frame_set,
            "del": frame_del,
        })
        prev_state = dict(lines)

    return {"frames": frames}
