"""Parsed git commit history for a codebase, including AI trailer and Antigravity transcript attribution.

Counting and parsing rules:
- One read-only `git log` call with `-c core.quotepath=false -c diff.renames=true -M --numstat -z -n 20000`
  over everything reachable from `HEAD`, reversed to oldest-first (at most the newest 20,000 commits).
- `h`: git abbreviated hash (`%h`); `ts`: committer timestamp (`%ct`, int); `author`: author name (`%an`);
  `subject`: `%s` capped at 200 characters.
- `helper`: text before `<` (trimmed) of the first `Co-Authored-By:` trailer (matched case-insensitively),
  or `"Antigravity"` when a trailer-less commit matches a local Antigravity transcript in
  `~/.gemini/antigravity/brain` (overrideable via `CODESTATS_AGY_BRAIN`; `""` disables lookup), else `""`.
- `ai`: True when `helper` contains (case-insensitively) one of:
  claude, gemini, antigravity, copilot, codex, cursor, gpt.
- Antigravity transcript matching:
  1. Direct commit output match (`[<branch> <short_hash>] ` in a transcript's command output), or
  2. Active session window match (`commit_ts` within `[turn_start - 60s, turn_end + 300s]` of a transcript
     referencing the codebase root folder or a path inside it).
  Transcript parses are cached in memory by `(path, mtime_ns, size)` so repeated scans cost near zero.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

VERSION = 1
MAX_COMMITS = 20_000
MAX_SUBJECT = 200
GIT_TIMEOUT = 180
AI_KEYWORDS = ("claude", "gemini", "antigravity", "copilot", "codex", "cursor", "gpt")

_FMT = (
    "%x1e%H%x1f%h%x1f%ct%x1f%an%x1f%P%x1f%s%x1f"
    "%(trailers:key=Co-Authored-By,valueonly,unfold,separator=%x1d)%x1c"
)

_TS_BYTES_RE = re.compile(rb'"created_at"\s*:\s*"([^"]+)"')
_COMMIT_OUT_RE = re.compile(rb"\[[\w./-]+ ([0-9a-f]{7,12})\] ")
_FILE_URI_BYTES_RE = re.compile(rb"file:///([A-Za-z](?:%3A|:)/[^\s\"'<>)\]\x00]{2,160})", re.I)
_WIN_PATH_BYTES_RE = re.compile(rb"([A-Za-z]:(?:\\\\\\\\|\\\\|/)[^\r\n\"'<>|*?`\x00]{2,160})")

# (mtime_ns, size, frozenset_hashes, tuple_norm_paths, tuple_segments)
_AGY_MEM_CACHE: dict[str, tuple[int, int, frozenset[str], tuple[str, ...], tuple[tuple[float, float], ...]]] = {}


def _empty() -> dict:
    return {"v": VERSION, "head": "", "commits": []}


def _brain_dir() -> Path | None:
    if "CODESTATS_AGY_BRAIN" in os.environ:
        raw = os.environ["CODESTATS_AGY_BRAIN"].strip()
        return Path(raw) if raw else None
    return Path.home() / ".gemini" / "antigravity" / "brain"


def _norm_win_path(raw: str) -> str:
    cleaned = raw.replace("\\\\", "\\").replace("/", "\\").rstrip("\\.,;:")
    if not cleaned:
        return ""
    return os.path.normcase(os.path.normpath(cleaned))


def _parse_iso_bytes(raw_b: bytes) -> float | None:
    s = raw_b.decode("ascii", errors="ignore").strip()
    if not s:
        return None
    if "." in s:
        s = re.sub(r"\.(\d{6})\d+", r".\1", s)
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(s).timestamp()
    except (ValueError, OSError, OverflowError):
        return None


def _index_transcript(tp: Path) -> tuple[frozenset[str], tuple[str, ...], tuple[tuple[float, float], ...]] | None:
    key = str(tp)
    try:
        st = tp.stat()
    except OSError:
        _AGY_MEM_CACHE.pop(key, None)
        return None
    mtime_ns = st.st_mtime_ns
    size = st.st_size
    cached = _AGY_MEM_CACHE.get(key)
    if cached is not None and cached[0] == mtime_ns and cached[1] == size:
        return cached[2], cached[3], cached[4]

    try:
        raw = tp.read_bytes()
    except OSError:
        return None

    hashes: set[str] = set()
    for m in _COMMIT_OUT_RE.finditer(raw):
        h = m.group(1).decode("ascii", errors="ignore").lower()
        if h:
            hashes.add(h)
            if len(h) > 7:
                hashes.add(h[:7])

    ts_vals: list[float] = []
    for m in _TS_BYTES_RE.finditer(raw):
        ts = _parse_iso_bytes(m.group(1))
        if ts is not None:
            ts_vals.append(ts)

    segs: list[tuple[float, float]] = []
    if ts_vals:
        ts_vals.sort()
        cur_a = ts_vals[0]
        cur_b = ts_vals[0]
        for t in ts_vals[1:]:
            if t - cur_b <= 900.0:
                cur_b = t
            else:
                segs.append((cur_a - 60.0, cur_b + 300.0))
                cur_a = t
                cur_b = t
        segs.append((cur_a - 60.0, cur_b + 300.0))

    paths: set[str] = set()
    for m in _FILE_URI_BYTES_RE.finditer(raw):
        u = unquote(m.group(1).decode("utf-8", errors="ignore"))
        np = _norm_win_path(u)
        if np:
            paths.add(np)
    for m in _WIN_PATH_BYTES_RE.finditer(raw):
        wp = m.group(1).decode("utf-8", errors="ignore")
        np = _norm_win_path(wp)
        if np:
            paths.add(np)

    h_frozen = frozenset(hashes)
    p_tuple = tuple(sorted(paths))
    s_tuple = tuple(segs)
    _AGY_MEM_CACHE[key] = (mtime_ns, size, h_frozen, p_tuple, s_tuple)
    return h_frozen, p_tuple, s_tuple


def _load_agy_index(root: Path) -> tuple[set[str], list[tuple[float, float]]]:
    """Return (all_committed_hashes, active_time_windows_for_root) from Antigravity transcripts."""
    brain = _brain_dir()
    if brain is None:
        return set(), []
    try:
        entries = list(os.scandir(brain))
    except OSError:
        return set(), []

    repo_norm = _norm_win_path(str(root.resolve()))
    repo_prefix = repo_norm + os.sep
    committed_hashes: set[str] = set()
    repo_windows: list[tuple[float, float]] = []

    for entry in entries:
        try:
            if not entry.is_dir():
                continue
        except OSError:
            continue
        tp = Path(entry.path) / ".system_generated" / "logs" / "transcript.jsonl"
        parsed = _index_transcript(tp)
        if parsed is None:
            continue
        h_set, p_tuple, s_tuple = parsed
        if h_set:
            committed_hashes.update(h_set)
        if s_tuple and p_tuple:
            for p in p_tuple:
                if p == repo_norm or p.startswith(repo_prefix):
                    repo_windows.extend(s_tuple)
                    break

    if len(repo_windows) > 1:
        repo_windows.sort()
        merged: list[tuple[float, float]] = [repo_windows[0]]
        for a, b in repo_windows[1:]:
            pa, pb = merged[-1]
            if a <= pb:
                merged[-1] = (pa, max(pb, b))
            else:
                merged.append((a, b))
        repo_windows = merged

    return committed_hashes, repo_windows


def _apply_antigravity_markers(root: Path, commits: list[dict]) -> list[dict]:
    """Attribute trailer-less commits matching Antigravity transcripts to helper='Antigravity', ai=True."""
    if not commits:
        return commits
    need_check = any(not c.get("ai") and not c.get("helper") for c in commits if isinstance(c, dict))
    if not need_check:
        return commits

    committed_hashes, repo_windows = _load_agy_index(root)
    if not committed_hashes and not repo_windows:
        return commits

    out: list[dict] = []
    for c in commits:
        if not isinstance(c, dict) or c.get("ai") or c.get("helper"):
            out.append(c)
            continue
        short_h = str(c.get("h") or "").lower()
        cts = int(c.get("ts") or 0)
        matched = bool(short_h and (short_h in committed_hashes or short_h[:7] in committed_hashes))
        if not matched and repo_windows and cts > 0:
            for a, b in repo_windows:
                if a <= cts <= b:
                    matched = True
                    break
                if a > cts:
                    break
        if matched:
            updated = dict(c)
            updated["helper"] = "Antigravity"
            updated["ai"] = True
            out.append(updated)
        else:
            out.append(c)
    return out


def _run_git(root: Path, *args: str) -> tuple[int, str]:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        r = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT,
            creationflags=flags,
        )
        return r.returncode, r.stdout
    except (OSError, subprocess.TimeoutExpired):
        return -1, ""


def _parse_helper(trailers_raw: str, author: str = "") -> tuple[str, bool]:
    if trailers_raw:
        for raw in trailers_raw.split("\x1d"):
            val = raw.strip()
            if not val:
                continue
            name = val.split("<", 1)[0].strip()
            if not name:
                return "", False
            low = name.lower()
            return name, any(k in low for k in AI_KEYWORDS)
    low_author = (author or "").strip().lower()
    if low_author and any(k in low_author for k in AI_KEYWORDS):
        return author.strip(), True
    return "", False


def _parse_numstat_z(body: str) -> tuple[list[list], list[list[str]]]:
    files: list[list] = []
    renames: list[list[str]] = []
    if not body:
        return files, renames
    tokens = body.lstrip("\r\n").split("\x00")
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if not tok:
            i += 1
            continue
        cols = tok.split("\t", 2)
        if len(cols) != 3:
            i += 1
            continue
        added = int(cols[0]) if cols[0].isdigit() else 0
        removed = int(cols[1]) if cols[1].isdigit() else 0
        path = cols[2]
        if path == "":
            if i + 2 < n:
                old_path = tokens[i + 1].replace("\\", "/")
                new_path = tokens[i + 2].replace("\\", "/")
                files.append([added, removed, new_path])
                renames.append([old_path, new_path])
                i += 3
            else:
                break
        else:
            files.append([added, removed, path.replace("\\", "/")])
            i += 1
    return files, renames


def _fetch_log(root: Path, rev_range: str | None = None) -> tuple[bool, str, list[dict], bool]:
    """Run one `git log` call. Returns (ok, newest_full_hash, commits_oldest_first, has_merge)."""
    args = [
        "-c", "core.quotepath=false",
        "-c", "diff.renames=true",
        "log", "-M", "--numstat", "-z",
        f"-n{MAX_COMMITS}",
        f"--pretty=format:{_FMT}",
    ]
    if rev_range:
        args.append(rev_range)
    code, out = _run_git(root, *args)
    if code != 0:
        return False, "", [], False

    newest_hash = ""
    commits_newest_first: list[dict] = []
    has_merge = False

    for chunk in out.split("\x1e"):
        if not chunk:
            continue
        header, sep, body = chunk.partition("\x1c")
        if not sep:
            continue
        parts = header.split("\x1f", 6)
        if len(parts) < 7:
            continue
        full_hash, short_hash, ts_s, author, parents_s, subject, trailers_s = parts
        if not newest_hash:
            newest_hash = full_hash
        try:
            ts = int(ts_s)
        except ValueError:
            ts = 0
        is_merge = len(parents_s.split()) > 1
        if is_merge:
            has_merge = True
            files: list[list] = []
            renames: list[list[str]] = []
        else:
            files, renames = _parse_numstat_z(body)
        helper, ai = _parse_helper(trailers_s, author)
        commits_newest_first.append({
            "h": short_hash,
            "ts": ts,
            "author": author,
            "helper": helper,
            "ai": ai,
            "subject": subject[:MAX_SUBJECT],
            "files": files,
            "renames": renames,
        })

    commits_newest_first.reverse()
    return True, newest_hash, commits_newest_first, has_merge


def _valid_prev(prev: dict | None) -> bool:
    return (
        isinstance(prev, dict)
        and prev.get("v") == VERSION
        and isinstance(prev.get("head"), str)
        and isinstance(prev.get("commits"), list)
    )


def load_commits(root: Path, prev: dict | None = None) -> dict:
    """Load the commit list for `root`, oldest first, at most the newest 20,000."""
    root = Path(root)
    if not root.is_dir():
        return _empty()

    if _valid_prev(prev) and prev["head"]:
        code, head_out = _run_git(root, "rev-parse", "--verify", "HEAD")
        head = head_out.strip() if code == 0 else ""
        if not head:
            return _empty()
        if head == prev["head"]:
            enriched = _apply_antigravity_markers(root, list(prev["commits"]))
            return {"v": VERSION, "head": head, "commits": enriched}
        anc_code, _ = _run_git(root, "merge-base", "--is-ancestor", prev["head"], head)
        if anc_code == 0:
            ok, _, new_commits, has_merge = _fetch_log(root, f"{prev['head']}..{head}")
            if ok and not has_merge:
                combined = (list(prev["commits"]) + new_commits)[-MAX_COMMITS:]
                enriched = _apply_antigravity_markers(root, combined)
                return {"v": VERSION, "head": head, "commits": enriched}

    ok, head, commits, _ = _fetch_log(root)
    if not ok or not head:
        return _empty()
    enriched = _apply_antigravity_markers(root, commits)
    return {"v": VERSION, "head": head, "commits": enriched}
