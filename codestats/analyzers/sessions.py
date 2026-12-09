"""Claude Code sessions analyzer (CONTRACTS 6.9, R8, R38, W16).

Approved rules (R0b, R8, R38, W16-8..W16-11):
- Session logs directory: CODESTATS_CLAUDE_PROJECTS when set (empty string "" means no sessions
  folder and returns nothing), else ~/.claude/projects. Read-only.
- enc(root): replace every character outside A-Za-z0-9 in str(Path(root)) with "-".
- Matching folders: exact enc(root) ("where": "main") or starting with
  enc(root) + "--claude-worktrees-" ("where": the suffix after that marker).
  Folder and .jsonl extension matching is case-insensitive on Windows (sys.platform == "win32").
- Exported helper iter_session_files(root) -> list[tuple[str, Path]] (imported by live.py, R38)
  returns direct *.jsonl files inside matching folders only (non-recursive).
- first_ts: epoch float (C 0.1) parsed from the first valid top-level "timestamp" or nested
  "snapshot.timestamp" (ISO-8601 string or finite numeric) in complete JSON lines within the
  first 64 KB; None if none found.
- title: customTitle of the last JSON line with obj.get("type") == "custom-title" within the
  last 16 MB (handles both compact and space-formatted JSON), stripped and capped at 200 chars;
  "" if none found.
- Cache: cache/<cid>/perfile-sessions.json via store.load_json/save_json in R8 envelope
  {"v": VERSION, "files": {full_path: [mtime_ns, size, [first_ts, title]]}}, pruning missing files.
- Output: {"sessions": [...], "count": total_found}; sessions sorted by (-last_ts, where, id)
  and capped at 100 while count holds the pre-cap total.
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from codestats import store

NAME = "sessions"
VERSION = 1

_HEAD_BYTES = 64 * 1024
_TAIL_BYTES = 16 * 1024 * 1024
_MAX_SESSIONS = 100
_MAX_TITLE_LEN = 200
_WORKTREE_MARKER = "--claude-worktrees-"
_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9]")


def enc(root: Path | str) -> str:
    """Encode a codebase root path into Claude Code's project folder name."""
    return _NON_ALNUM_RE.sub("-", str(Path(root)))


def _projects_dir() -> Path | None:
    if "CODESTATS_CLAUDE_PROJECTS" in os.environ:
        raw = os.environ["CODESTATS_CLAUDE_PROJECTS"]
        if not raw:
            return None
        return Path(raw)
    return Path.home() / ".claude" / "projects"


def iter_session_files(root: Path | str) -> list[tuple[str, Path]]:
    """Return [(where, path), ...] for direct *.jsonl files matching root (CONTRACTS 6.9, R38)."""
    proj_dir = _projects_dir()
    if proj_dir is None:
        return []
    encoded = enc(root)
    wt_prefix = encoded + _WORKTREE_MARKER
    fold = sys.platform == "win32"
    enc_cmp = encoded.lower() if fold else encoded
    wt_cmp = wt_prefix.lower() if fold else wt_prefix

    found: list[tuple[str, Path]] = []
    try:
        top_entries = list(os.scandir(proj_dir))
    except OSError:
        return []

    for entry in top_entries:
        try:
            if not entry.is_dir():
                continue
        except OSError:
            continue
        name = entry.name
        name_cmp = name.lower() if fold else name
        if name_cmp == enc_cmp:
            where = "main"
        elif name_cmp.startswith(wt_cmp):
            where = name[len(wt_prefix):]
        else:
            continue

        try:
            children = list(os.scandir(entry.path))
        except OSError:
            continue
        for child in children:
            try:
                if not child.is_file():
                    continue
            except OSError:
                continue
            cname = child.name.lower() if fold else child.name
            if cname.endswith(".jsonl"):
                found.append((where, Path(child.path)))

    found.sort(key=lambda item: (item[0], str(item[1])))
    return found


def _parse_ts(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        try:
            f = datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
            return f if math.isfinite(f) else None
        except (ValueError, OSError, OverflowError):
            return None
    return None


def _extract_first_ts(head_chunk: bytes, truncated: bool) -> float | None:
    lines = head_chunk.split(b"\n")
    if truncated and lines:
        lines.pop()
    for raw in lines:
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        ts = _parse_ts(obj.get("timestamp"))
        if ts is None:
            snap = obj.get("snapshot")
            if isinstance(snap, dict):
                ts = _parse_ts(snap.get("timestamp"))
        if ts is not None:
            return ts
    return None


def _extract_title(tail_chunk: bytes, truncated: bool) -> str:
    lines = tail_chunk.split(b"\n")
    if truncated and lines:
        lines.pop(0)
    for raw in reversed(lines):
        if b"custom-title" not in raw:
            continue
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("type") == "custom-title":
            val = obj.get("customTitle")
            if isinstance(val, str):
                return val.strip()[:_MAX_TITLE_LEN]
            return ""
    return ""


def _inspect_session(path: Path, size: int) -> tuple[float | None, str]:
    try:
        with path.open("rb") as fh:
            if size <= _TAIL_BYTES:
                data = fh.read()
                head_chunk = data[:_HEAD_BYTES]
                head_truncated = len(data) > _HEAD_BYTES
                tail_chunk = data
                tail_truncated = False
            else:
                head_chunk = fh.read(_HEAD_BYTES)
                head_truncated = True
                offset = size - _TAIL_BYTES
                fh.seek(offset - 1)
                prev_byte = fh.read(1)
                tail_chunk = fh.read(_TAIL_BYTES)
                tail_truncated = prev_byte != b"\n"
    except OSError:
        return None, ""
    return _extract_first_ts(head_chunk, head_truncated), _extract_title(tail_chunk, tail_truncated)


def analyze(ctx) -> dict[str, Any]:
    """Scan Claude Code session logs for ctx.root and return up to 100 newest sessions."""
    loaded = store.load_json(ctx.cid, "perfile-sessions")
    old_files: dict[str, Any] = {}
    if isinstance(loaded, dict) and loaded.get("v") == VERSION and isinstance(loaded.get("files"), dict):
        old_files = loaded["files"]

    new_files: dict[str, list[Any]] = {}
    items: list[dict[str, Any]] = []

    for where, path in iter_session_files(ctx.root):
        try:
            st = path.stat()
        except OSError:
            continue
        mtime_ns = st.st_mtime_ns
        size = st.st_size
        last_ts = float(st.st_mtime)
        key = str(path)

        cached = old_files.get(key)
        if (
            isinstance(cached, (list, tuple))
            and len(cached) >= 3
            and cached[0] == mtime_ns
            and cached[1] == size
            and isinstance(cached[2], (list, tuple))
            and len(cached[2]) == 2
            and (cached[2][0] is None or isinstance(cached[2][0], (int, float)))
            and isinstance(cached[2][1], str)
        ):
            first_ts = None if cached[2][0] is None else float(cached[2][0])
            title = cached[2][1]
        else:
            first_ts, title = _inspect_session(path, size)

        new_files[key] = [mtime_ns, size, [first_ts, title]]
        items.append(
            {
                "id": path.stem,
                "title": title,
                "first_ts": first_ts,
                "last_ts": last_ts,
                "bytes": size,
                "where": where,
            }
        )

    store.save_json(ctx.cid, "perfile-sessions", {"v": VERSION, "files": new_files})
    items.sort(key=lambda s: (-s["last_ts"], s["where"], s["id"]))
    return {
        "sessions": items[:_MAX_SESSIONS],
        "count": len(items),
    }
