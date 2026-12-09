"""Working-now live snapshot across registered codebases (CONTRACTS 10, R38, R40).

Counting and snapshot rules (approved W20-10, R38, R40):
- snapshot() -> {"at": float, "codebases": {cid: {"name", "active", "last_change_ts", "changed_files", "sessions_active"}}}.
- Cached at most 20 s per (data_dir, CODESTATS_CLAUDE_PROJECTS), recomputed only when asked.
- Missing folders in recent.json are omitted from "codebases".
- Repositories run read-only `git --no-optional-locks -c core.quotepath=false status --porcelain`
  (never touches .git/index.lock or .git/index mtime); changed_files is an int count of non-empty lines.
- last_change_ts is the newest mtime across up to 200 changed paths, .git/HEAD and .git/index
  (resolving gitdir: when .git is a worktree file), and active Claude sessions (< 180 s old), or None.
- sessions_active counts session files from codestats.analyzers.sessions.iter_session_files(root)
  modified within the last 180 s (now - mtime < 180).
- active is True when a repository change occurred in the last 300 s (now - ts < 300) or sessions_active > 0.
- Non-repositories report changed_files = 0 and check sessions only.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from codestats import store
from codestats.analyzers import sessions

CACHE_TTL = 20.0
ACTIVE_CHANGE_WINDOW = 300.0
ACTIVE_SESSION_WINDOW = 180.0
MAX_CHANGED_STAT = 200
GIT_TIMEOUT = 5.0

_cache_lock = threading.Lock()
_cache_key: tuple[str, str | None] | None = None
_cache_at: float = 0.0
_cache_value: dict | None = None


def _git_status_porcelain(root: Path) -> str | None:
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        r = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.quotepath=false", "-C", str(root), "status", "--porcelain"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT,
            creationflags=flags,
        )
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _resolve_git_dir(root: Path) -> Path | None:
    dot_git = root / ".git"
    try:
        if dot_git.is_dir():
            return dot_git
        if dot_git.is_file():
            text = dot_git.read_text(encoding="utf-8", errors="replace")
            first = text.splitlines()[0].strip() if text else ""
            if first.lower().startswith("gitdir:"):
                raw = first[7:].strip()
                if raw:
                    return (root / raw).resolve()
    except OSError:
        return None
    return None


def _parse_porcelain_path(line: str) -> str:
    if len(line) < 4:
        return ""
    xy = line[:2]
    raw = line[3:]
    if (xy[0] in ("R", "C") or xy[1] in ("R", "C")) and " -> " in raw:
        raw = raw.split(" -> ", 1)[1]
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        raw = raw[1:-1]
    return raw


def _probe_one(cid: str, root_str: str, now: float) -> tuple[str, dict] | None:
    root = Path(root_str)
    try:
        if not root.is_dir():
            return None
    except OSError:
        return None

    name = root.name or root_str
    changed_files = 0
    repo_change_ts: float | None = None

    git_dir = _resolve_git_dir(root)
    if git_dir is not None:
        out = _git_status_porcelain(root)
        if out is not None:
            lines = [ln for ln in out.splitlines() if len(ln) >= 4 and ln.strip()]
            changed_files = len(lines)
            for ln in lines[:MAX_CHANGED_STAT]:
                rel = _parse_porcelain_path(ln)
                if not rel:
                    continue
                try:
                    mtime = (root / rel).stat().st_mtime
                except OSError:
                    continue
                if repo_change_ts is None or mtime > repo_change_ts:
                    repo_change_ts = mtime

        for meta_name in ("HEAD", "index"):
            try:
                mtime = (git_dir / meta_name).stat().st_mtime
            except OSError:
                continue
            if repo_change_ts is None or mtime > repo_change_ts:
                repo_change_ts = mtime

    sessions_active = 0
    session_max_ts: float | None = None
    try:
        sess_files = sessions.iter_session_files(root)
    except Exception:
        sess_files = []

    for item in sess_files or ():
        try:
            _, s_path = item
            mtime = Path(s_path).stat().st_mtime
        except (OSError, TypeError, ValueError):
            continue
        if (now - mtime) < ACTIVE_SESSION_WINDOW:
            sessions_active += 1
            if session_max_ts is None or mtime > session_max_ts:
                session_max_ts = mtime

    last_change_ts: float | None = repo_change_ts
    if session_max_ts is not None and (last_change_ts is None or session_max_ts > last_change_ts):
        last_change_ts = session_max_ts

    active = bool(
        (repo_change_ts is not None and (now - repo_change_ts) < ACTIVE_CHANGE_WINDOW)
        or sessions_active > 0
    )

    return cid, {
        "name": name,
        "active": active,
        "last_change_ts": last_change_ts,
        "changed_files": changed_files,
        "sessions_active": sessions_active,
    }


def _compute_snapshot() -> dict:
    now = time.time()
    targets: list[tuple[str, str]] = []
    seen: set[str] = set()
    for root_str in store.load_recent():
        cid = store.codebase_id(root_str)
        if cid in seen:
            continue
        seen.add(cid)
        targets.append((cid, root_str))

    codebases: dict[str, dict] = {}
    if len(targets) <= 1:
        for cid, root_str in targets:
            res = _probe_one(cid, root_str, now)
            if res is not None:
                codebases[res[0]] = res[1]
    else:
        max_workers = min(8, len(targets))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = [pool.submit(_probe_one, cid, root_str, now) for cid, root_str in targets]
            for fut in futs:
                try:
                    res = fut.result()
                except Exception:
                    continue
                if res is not None:
                    codebases[res[0]] = res[1]

    return {
        "at": now,
        "codebases": codebases,
    }


def snapshot() -> dict:
    """Return cached live working-now snapshot, recomputing at most every 20 seconds."""
    global _cache_key, _cache_at, _cache_value
    key = (str(store.data_dir()).lower(), os.environ.get("CODESTATS_CLAUDE_PROJECTS"))
    with _cache_lock:
        now = time.time()
        if _cache_value is not None and _cache_key == key and (now - _cache_at) < CACHE_TTL:
            return _cache_value
        result = _compute_snapshot()
        _cache_key = key
        _cache_at = result["at"]
        _cache_value = result
        return result
