"""Folder and git repository scanner (CONTRACTS 2, R27, R30).

Counting and formatting rules (R30 / R0b):
- Every git subprocess runs with `-c core.quotepath=false`.
- `schema` is 2; `id` is sha1(str(root).lower())[:12]; `scanned_ts` is time.time().
- `files` lists every readable non-binary code-language file (<= MAX_TEXT), sorted by relative
  forward-slash path: [path, language, code, comment, blank, bytes, changes_90d, todos].
- `folders` is built only from `files`, always includes `""` (all zeros when `files` is empty),
  and aggregates every descendant into each ancestor folder.
- `git.stashes` is an int (count of lines from `git stash list`).
- `git.branches` holds up to 20 local branches sorted by (-last_ts, name).
- `git.default_branch` uses `refs/remotes/origin/HEAD` short name, else local `main`, else local
  `master`, else current branch (`""` when detached with none of those -> `not_in_default` = 0).
  When `default_branch` is not a local branch, `not_in_default` compares against
  `refs/remotes/origin/<default_branch>` if present.
- `git.worktrees` excludes the scanned folder itself, normalizes paths to forward slashes, and
  uses `""` for detached worktree branches.
- `git.changes` holds up to 50 [two_letter_status, path] entries from `git status --porcelain`;
  `git.changes_ts` is the newest mtime among those listed 50 that exist (using the new path for
  `old -> new` renames), or None.
- `file_cache` caches both code-language and NOT_CODE language files as
  `{posix_path: [mtime_ns, size, language, code, comment, blank, {"TODO": n, ...}]}` in place,
  reusing unchanged (mtime_ns, size, language) entries and dropping gone files.
- `growth_series` is unchanged (R5); `NOT_CODE` and `LANGS` are re-exported (R27).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import tomllib
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from codestats.config import LANGS, MAX_TEXT, NOT_CODE, SKIP_DIRS, TEST_RE, TODO_RE

__all__ = [
    "LANGS",
    "NOT_CODE",
    "git",
    "list_files",
    "count_lines",
    "dependencies",
    "weekday_counts",
    "growth_series",
    "scan",
]


def git(root: Path, *args: str) -> str | None:
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        r = subprocess.run(
            ["git", "-C", str(root), "-c", "core.quotepath=false", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=flags,
        )
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def list_files(root: Path, is_git: bool) -> list[Path]:
    if is_git:
        out = git(root, "ls-files", "-co", "--exclude-standard", "-z")
        if out is not None:
            files = [root / p for p in out.split("\0") if p]
            return [f for f in files if f.is_file() and not (set(f.relative_to(root).parts[:-1]) & SKIP_DIRS)]
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        files += [Path(dirpath) / f for f in filenames]
    return files


def count_lines(text: str, line_c: str | None, block: tuple[str, str] | None) -> tuple[int, int, int]:
    code = comment = blank = 0
    in_block = False
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            blank += 1
        elif in_block:
            comment += 1
            if block and block[1] in s:
                in_block = False
        elif block and s.startswith(block[0]):
            comment += 1
            in_block = block[1] not in s[len(block[0]):]
        elif line_c and (s.upper().startswith("REM ") or s.startswith("::") if line_c == "REM" else s.startswith(line_c)):
            comment += 1
        else:
            code += 1
    return code, comment, blank


def dependencies(root: Path) -> list[tuple[str, int, list[str]]]:
    found = []

    def add(rel: str, names: list[str]):
        names = sorted({n for n in names if n})
        found.append((rel, len(names), names))

    for f in list(root.glob("requirements*.txt")) + list(root.glob("*/requirements*.txt")):
        names = [re.split(r"[<>=!~\[; ]", ln.strip(), maxsplit=1)[0] for ln in f.read_text(errors="replace").splitlines()
                 if ln.strip() and not ln.strip().startswith(("#", "-"))]
        add(str(f.relative_to(root)), names)
    for f in list(root.glob("package.json")) + list(root.glob("*/package.json")):
        if "node_modules" in f.parts:
            continue
        try:
            d = json.loads(f.read_text(errors="replace"))
            add(str(f.relative_to(root)), list(d.get("dependencies", {})) + list(d.get("devDependencies", {})))
        except ValueError:
            pass
    for f in list(root.glob("pyproject.toml")) + list(root.glob("*/pyproject.toml")):
        try:
            d = tomllib.loads(f.read_text(errors="replace"))
            deps = d.get("project", {}).get("dependencies", []) + list(d.get("tool", {}).get("poetry", {}).get("dependencies", {}))
            add(str(f.relative_to(root)), [re.split(r"[<>=!~\[; ]", x, maxsplit=1)[0] for x in deps if x != "python"])
        except (tomllib.TOMLDecodeError, TypeError):
            pass
    for f in root.glob("Cargo.toml"):
        try:
            add("Cargo.toml", list(tomllib.loads(f.read_text(errors="replace")).get("dependencies", {})))
        except tomllib.TOMLDecodeError:
            pass
    for f in root.glob("go.mod"):
        add("go.mod", [ln.split()[0] for ln in f.read_text(errors="replace").splitlines()
                       if ln.startswith("\t") and "." in ln.split()[0]])
    return found


def weekday_counts(root: Path) -> list[int]:
    """Commits per weekday over the last year, Monday first."""
    days = [0] * 7
    for ln in (git(root, "log", "--since=1.year", "--date=format:%w", "--pretty=%ad") or "").split():
        if ln.isdigit():
            days[(int(ln) + 6) % 7] += 1  # %w: 0 = Sunday
    return days


def growth_series(root: Path, lines_now: int) -> list[tuple[float, int]]:
    """Approximate size of the source code (all lines of code-language files) over time, worked backwards
    from today's count using git's added/removed line totals. Daily points for repos younger than ~10
    weeks, otherwise weekly points for the last 26 weeks."""
    stamps = (git(root, "log", "--reverse", "--pretty=%ct") or "").split()
    age_days = (time.time() - int(stamps[0])) / 86400 if stamps and stamps[0].isdigit() else 0
    period, buckets = (86400, int(age_days) + 2) if age_days <= 70 else (7 * 86400, 26)
    out = git(root, "log", f"--since={buckets * period // 86400}.days", "--numstat", "--pretty=format:@%ct") or ""
    code_ext = {e for e, (lang, _, _) in LANGS.items() if lang not in NOT_CODE}
    now = time.time()
    net = [0] * buckets  # index 0 = the current period
    stamp = now
    for ln in out.splitlines():
        if ln.startswith("@"):
            stamp = int(ln[1:])
            continue
        parts = ln.split("\t")
        if len(parts) != 3 or not parts[0].isdigit():
            continue
        path = parts[2].replace("{", "").replace("}", "").split(" => ")[-1]
        if Path(path).suffix.lower() not in code_ext or set(Path(path).parts[:-1]) & SKIP_DIRS:
            continue
        k = int((now - stamp) // period)
        if 0 <= k < buckets:
            net[k] += int(parts[0]) - int(parts[1])
    series, size = [], lines_now
    for k in range(buckets):  # walk back in time
        series.append((now - k * period, size))
        size -= net[k]
    series.append((now - buckets * period, size))
    return [(t, max(0, s)) for t, s in reversed(series)]


def _unquote_git_path(p: str) -> str:
    if len(p) >= 2 and p[0] == '"' and p[-1] == '"':
        return p[1:-1]
    return p


def _parse_worktrees(root: Path) -> list[list]:
    out = git(root, "worktree", "list", "--porcelain")
    if not out:
        return []
    self_key = os.path.normcase(os.path.realpath(str(root)))
    result: list[list] = []
    cur: dict[str, str] = {}

    def flush() -> None:
        wt_path = cur.get("worktree")
        if not wt_path:
            return
        if os.path.normcase(os.path.realpath(wt_path)) == self_key:
            return
        norm_path = wt_path.replace("\\", "/")
        raw_branch = cur.get("branch", "")
        if raw_branch.startswith("refs/heads/"):
            wt_branch = raw_branch[len("refs/heads/"):]
        else:
            wt_branch = ""
        head = cur.get("HEAD", "")
        valid_head = bool(head and set(head) != {"0"})
        short_head = head[:7] if valid_head else ""
        last_ts: int | None = None
        if valid_head:
            ts_s = (git(root, "show", "-s", "--format=%ct", head) or "").strip()
            if ts_s.isdigit():
                last_ts = int(ts_s)
        result.append([norm_path, wt_branch, short_head, last_ts])

    for ln in out.splitlines():
        if not ln.strip():
            flush()
            cur = {}
            continue
        if ln.startswith("worktree "):
            cur["worktree"] = ln[len("worktree "):]
        elif ln.startswith("HEAD "):
            cur["HEAD"] = ln[len("HEAD "):].strip()
        elif ln.startswith("branch "):
            cur["branch"] = ln[len("branch "):].strip()
        elif ln == "detached":
            cur["branch"] = ""
    flush()
    return result


def _scan_git(root: Path, src_lines: list[tuple[int, str, str]], code_lines_total: int) -> tuple[dict, Counter]:
    now = time.time()
    stamps = [int(x) for x in (git(root, "log", "--since=26.weeks", "--pretty=%ct") or "").split()]
    weeks = [0] * 26
    for s in stamps:
        k = int((now - s) // (7 * 86400))
        if 0 <= k < 26:
            weeks[25 - k] += 1

    last_raw = (git(root, "log", "-1", "--pretty=%cr%x1f%s%x1f%an") or "").strip().split("\x1f")
    last_ts_s = (git(root, "log", "-1", "--pretty=%ct") or "").strip()
    last_ts = int(last_ts_s) if last_ts_s.isdigit() else None

    authors = Counter((git(root, "log", "--since=1.year", "--pretty=%an") or "").splitlines())
    churn = Counter(
        ln for ln in (git(root, "log", "--since=90.days", "--name-only", "--pretty=format:") or "").splitlines()
        if ln.strip()
    )
    line_of = {rel.replace("\\", "/"): code for code, rel, _ in src_lines}

    branch = (git(root, "branch", "--show-current") or "").strip()

    status_out = git(root, "status", "--porcelain") or ""
    status_lines = [ln for ln in status_out.splitlines() if ln.strip()]
    dirty = len(status_lines)
    changes: list[list[str]] = []
    for ln in status_lines[:50]:
        if len(ln) >= 4:
            changes.append([ln[:2], ln[3:]])

    mtimes: list[float] = []
    for _st, ch_path in changes:
        target = ch_path.split(" -> ", 1)[1] if " -> " in ch_path else ch_path
        target = _unquote_git_path(target)
        p = root / target
        try:
            if p.exists():
                mtimes.append(p.stat().st_mtime)
        except OSError:
            pass
    changes_ts = max(mtimes) if mtimes else None

    has_remote = bool((git(root, "remote") or "").strip())
    origin_raw = git(root, "remote", "get-url", "origin")
    origin = origin_raw.strip() if origin_raw and origin_raw.strip() else None

    raw_branches = (
        git(
            root,
            "for-each-ref",
            "--format=%(refname:short)%1f%(committerdate:unix)%1f%(HEAD)%1f%(upstream:short)",
            "refs/heads/",
        )
        or ""
    )
    parsed_branches: list[tuple[str, int, bool, str]] = []
    for ln in raw_branches.splitlines():
        if not ln:
            continue
        parts = ln.split("\x1f")
        if len(parts) < 4:
            continue
        b_name, b_ts_s, b_head, b_up = parts[0], parts[1], parts[2], parts[3]
        b_ts = int(b_ts_s) if b_ts_s.isdigit() else 0
        parsed_branches.append((b_name, b_ts, b_head == "*", b_up))
    local_branch_names = {b[0] for b in parsed_branches}

    origin_head = (git(root, "symbolic-ref", "refs/remotes/origin/HEAD") or "").strip()
    if origin_head.startswith("refs/remotes/origin/"):
        default_branch = origin_head[len("refs/remotes/origin/"):]
    elif origin_head:
        default_branch = origin_head.split("/", 1)[-1]
    elif "main" in local_branch_names:
        default_branch = "main"
    elif "master" in local_branch_names:
        default_branch = "master"
    else:
        default_branch = branch

    default_ref: str | None = None
    if default_branch:
        if default_branch in local_branch_names:
            default_ref = f"refs/heads/{default_branch}"
        elif git(root, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{default_branch}") is not None:
            default_ref = f"refs/remotes/origin/{default_branch}"

    parsed_branches.sort(key=lambda b: (-b[1], b[0]))
    branches: list[list] = []
    for b_name, b_ts, is_cur, b_up in parsed_branches[:20]:
        b_ahead: int | None = None
        b_behind: int | None = None
        if b_up:
            lr = (git(root, "rev-list", "--left-right", "--count", f"{b_up}...refs/heads/{b_name}") or "").strip().split()
            if len(lr) == 2 and lr[0].isdigit() and lr[1].isdigit():
                b_behind, b_ahead = int(lr[0]), int(lr[1])
        if not default_ref or b_name == default_branch:
            not_in_def = 0
        else:
            cnt = (git(root, "rev-list", "--count", f"{default_ref}..refs/heads/{b_name}") or "").strip()
            not_in_def = int(cnt) if cnt.isdigit() else 0
        branches.append([b_name, b_ts, b_ahead, b_behind, is_cur, not_in_def])

    upstream_raw = git(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    upstream = upstream_raw.strip() if upstream_raw and upstream_raw.strip() else None
    ahead: int | None = None
    behind: int | None = None
    unpushed: list[list] = []
    if upstream:
        lr = (git(root, "rev-list", "--left-right", "--count", "@{u}...HEAD") or "").strip().split()
        if len(lr) == 2 and lr[0].isdigit() and lr[1].isdigit():
            behind, ahead = int(lr[0]), int(lr[1])
        up_out = git(root, "log", "@{u}..HEAD", "-n", "20", "--pretty=format:%h%x1f%s%x1f%ct") or ""
        for ln in up_out.splitlines():
            if not ln:
                continue
            parts = ln.split("\x1f")
            if len(parts) == 3 and parts[2].isdigit():
                unpushed.append([parts[0], parts[1], int(parts[2])])

    stash_out = git(root, "stash", "list") or ""
    stashes = len([ln for ln in stash_out.splitlines() if ln.strip()])

    worktrees = _parse_worktrees(root)

    git_info = {
        "weeks": weeks,
        "commits_26w": len(stamps),
        "commits_total": int((git(root, "rev-list", "--count", "HEAD") or "0").strip() or 0),
        "first": (git(root, "log", "--reverse", "--pretty=%cs") or "").split("\n")[0],
        "last": last_raw if len(last_raw) == 3 else None,
        "last_ts": last_ts,
        "authors": authors.most_common(6),
        "branch": branch,
        "dirty": dirty,
        "churn": [(n, p, line_of.get(p)) for p, n in churn.most_common(8)],
        "weekday": weekday_counts(root),
        "growth": growth_series(root, code_lines_total),
        "has_remote": has_remote,
        "origin": origin,
        "default_branch": default_branch,
        "upstream": upstream,
        "ahead": ahead,
        "behind": behind,
        "unpushed": unpushed,
        "changes": changes,
        "changes_ts": changes_ts,
        "stashes": stashes,
        "branches": branches,
        "worktrees": worktrees,
    }
    return git_info, churn


def scan(root: Path, file_cache: dict | None = None) -> dict:
    root = Path(root)
    t0 = time.perf_counter()
    scanned_ts = time.time()
    cid = hashlib.sha1(str(root).lower().encode()).hexdigest()[:12]
    is_git = git(root, "rev-parse", "--is-inside-work-tree") is not None
    files = list_files(root, is_git)
    langs = defaultdict(lambda: {"files": 0, "code": 0, "comment": 0, "blank": 0})
    sizes, src_lines, todos = [], [], Counter()
    todo_kinds = Counter()
    # rel_posix -> (all_lines, code, comment, blank, size, language, file_todos)
    src_meta: dict[str, tuple[int, int, int, int, int, str, int]] = {}
    total_bytes = 0
    test = {"files": 0, "lines": 0}
    src = {"files": 0, "lines": 0}
    seen_cache_paths: set[str] = set()

    for f in files:
        try:
            st = f.stat()
            size = st.st_size
            mtime_ns = st.st_mtime_ns
        except OSError:
            continue
        rel = str(f.relative_to(root))
        rel_posix = rel.replace("\\", "/")
        total_bytes += size
        sizes.append((size, rel))
        lang = LANGS.get(f.suffix.lower())
        if not lang or size > MAX_TEXT:
            continue
        name, line_c, block = lang

        cached = file_cache.get(rel_posix) if file_cache is not None else None
        if (
            isinstance(cached, (list, tuple))
            and len(cached) == 7
            and cached[0] == mtime_ns
            and cached[1] == size
            and cached[2] == name
            and isinstance(cached[6], dict)
        ):
            code, comment, blank, file_todo_kinds = cached[3], cached[4], cached[5], cached[6]
            seen_cache_paths.add(rel_posix)
        else:
            try:
                data = f.read_bytes()
            except OSError:
                continue
            if b"\0" in data[:8192]:
                continue
            text = data.decode("utf-8", errors="replace")
            code, comment, blank = count_lines(text, line_c, block)
            file_todo_kinds: dict[str, int] = {}
            if name not in NOT_CODE:
                for m in TODO_RE.finditer(text):
                    k = m.group(1)
                    file_todo_kinds[k] = file_todo_kinds.get(k, 0) + 1
            if file_cache is not None:
                file_cache[rel_posix] = [mtime_ns, size, name, code, comment, blank, file_todo_kinds]
                seen_cache_paths.add(rel_posix)

        L = langs[name]
        L["files"] += 1
        L["code"] += code
        L["comment"] += comment
        L["blank"] += blank
        if name in NOT_CODE:
            continue
        src_lines.append((code, rel, name))
        file_todos = sum(file_todo_kinds.values())
        src_meta[rel_posix] = (code + comment + blank, code, comment, blank, size, name, file_todos)
        bucket = test if TEST_RE.search(rel) else src
        bucket["files"] += 1
        bucket["lines"] += code
        if file_todos:
            todos[rel] += file_todos
            for k, v in file_todo_kinds.items():
                todo_kinds[k] += v

    if file_cache is not None:
        for gone in [k for k in file_cache if k not in seen_cache_paths]:
            del file_cache[gone]

    code_lines_total = sum(v[0] for v in src_meta.values())
    info = {
        "schema": 2,
        "id": cid,
        "root": str(root),
        "name": root.name,
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "scanned_ts": scanned_ts,
        "is_git": is_git,
        "n_files": len(files),
        "bytes": total_bytes,
        "langs": dict(langs),
        "largest_files": sorted(sizes, reverse=True)[:10],
        "largest_src": sorted(src_lines, reverse=True)[:10],
        "todos": todos.most_common(8),
        "todo_total": sum(todos.values()),
        "todo_kinds": dict(todo_kinds),
        "test": test,
        "src": src,
        "deps": dependencies(root),
        "code_lines_total": code_lines_total,
    }

    churn = Counter()
    if is_git:
        git_info, churn = _scan_git(root, src_lines, code_lines_total)
        info["git"] = git_info

    # Per-file rows (sorted by path) and aggregated folder totals (always includes "")
    file_rows: list[list] = []
    folders: dict[str, dict[str, int]] = {
        "": {"files": 0, "code": 0, "comment": 0, "blank": 0, "bytes": 0, "todos": 0, "churn": 0}
    }
    for rel_posix in sorted(src_meta.keys()):
        _all_lines, code, comment, blank, size, lang_name, f_todos = src_meta[rel_posix]
        c90 = churn.get(rel_posix, 0)
        file_rows.append([rel_posix, lang_name, code, comment, blank, size, c90, f_todos])
        parts = rel_posix.split("/")[:-1]
        ancestors = [""]
        for i in range(len(parts)):
            ancestors.append("/".join(parts[:i + 1]))
        for anc in ancestors:
            fd = folders.get(anc)
            if fd is None:
                fd = {"files": 0, "code": 0, "comment": 0, "blank": 0, "bytes": 0, "todos": 0, "churn": 0}
                folders[anc] = fd
            fd["files"] += 1
            fd["code"] += code
            fd["comment"] += comment
            fd["blank"] += blank
            fd["bytes"] += size
            fd["todos"] += f_todos
            fd["churn"] += c90
    info["files"] = file_rows
    info["folders"] = folders

    # Hotspots: big files that keep changing rank highest (without git, size alone).
    hot = [
        {"path": rel_posix, "lines": code, "bytes": size, "lang": lang_name, "churn": churn.get(rel_posix, 0)}
        for rel_posix, (_all_lines, code, _c, _b, size, lang_name, _t) in src_meta.items()
    ]
    mx_c = max((h["churn"] for h in hot), default=0) or 1
    mx_l = max((h["lines"] for h in hot), default=0) or 1
    for h in hot:
        h["score"] = (0.6 * h["churn"] / mx_c + 0.4 * h["lines"] / mx_l) if churn else h["lines"] / mx_l
    info["hotspots"] = sorted(hot, key=lambda h: -h["score"])[:8]
    info["seconds"] = round(time.perf_counter() - t0, 2)
    return info
