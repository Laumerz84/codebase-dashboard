"""Code map data payload built from saved scan/analyzer JSON (CONTRACTS 11, R8, R41).

Counting and contract rules (R0b, R8, R41, W21-10, W21-11, W21-13):
- Reads saved files only (core.json, commits.json, perfile-tangle.json / tangle.json,
  duplicates.json): zero git calls.
- When `cid` has never been scanned (no core.json), returns
  `{"files": [], "people": [], "scanned_ts": None}` (R41, W21-13).
- Each row in `files` (in `core["files"]` path-sorted order) has 11 elements (C 11 + R41):
  `[path, language, lines, changes_90d, last_ts, max_score, who, dirty, todos, dup_lines, top_fn]`.
- `lines` is code lines (`core["files"][i][2]`); `changes_90d` is `core["files"][i][6]`;
  `todos` is `core["files"][i][7]`.
- `last_ts` is the newest commit timestamp touching the file, or `None` when no commits touch it.
- `who`: for each commit touching a file, if `commit["ai"]` is True and `helper` is non-empty,
  credit the normalized AI helper instead of `author` (case-insensitive substring match:
  claude->"Claude", gemini->"Gemini", antigravity->"Antigravity", copilot->"Copilot",
  codex->"Codex", cursor->"Cursor", gpt->"GPT", else raw `helper`); otherwise credit `author`.
  Pick the person with the most commits on that file, breaking ties alphabetically; `""` if none.
- `people`: `[[name, is_ai], ...]` for distinct non-empty `who` values across `files`,
  sorted by file count descending then name ascending (R41, W21-10).
- `dirty`: `1` when the path matches an entry in `core["git"]["changes"]` (exact path,
  rename target after ` -> `, or inside a `dir/` untracked directory entry), else `0`.
- `max_score` is `tangle["files"][path][2]` (falling back to per-file tangle max, else `0`).
- `dup_lines` is `int(duplicates["by_file"].get(path, 0))` (else `0`).
- `top_fn` is the name of the highest-scoring function for the file from `perfile-tangle.json`
  (tie-broken by length desc, line asc, name asc; fallback to `tangle["functions"]`), or `""`.
"""
from __future__ import annotations

from typing import Any

from codestats import context, store

_AI_CANON: tuple[tuple[str, str], ...] = (
    ("claude", "Claude"),
    ("gemini", "Gemini"),
    ("antigravity", "Antigravity"),
    ("copilot", "Copilot"),
    ("codex", "Codex"),
    ("cursor", "Cursor"),
    ("gpt", "GPT"),
)


def _norm_ai_helper(helper: str) -> str:
    low = helper.lower()
    for needle, canon in _AI_CANON:
        if needle in low:
            return canon
    return helper


def _commit_credit(commit: dict[str, Any]) -> tuple[str, bool]:
    if commit.get("ai"):
        helper = str(commit.get("helper") or "").strip()
        if helper:
            return _norm_ai_helper(helper), True
    author = str(commit.get("author") or "").strip()
    if author:
        return author, False
    return "", False


def _dirty_matchers(core: dict[str, Any]) -> tuple[set[str], list[str]]:
    git_info = core.get("git")
    if not isinstance(git_info, dict):
        return set(), []
    changes = git_info.get("changes")
    if not isinstance(changes, list):
        return set(), []
    exact: set[str] = set()
    dirs: list[str] = []
    for entry in changes:
        if not isinstance(entry, (list, tuple)) or len(entry) < 2:
            continue
        raw = str(entry[1]).replace("\\", "/")
        for candidate in (raw, raw.split(" -> ")[-1]):
            if not candidate:
                continue
            if candidate.endswith("/"):
                dirs.append(candidate)
            else:
                exact.add(candidate)
    return exact, dirs


def _top_fn_and_score(fns: list[Any] | None) -> tuple[str, int]:
    if not fns:
        return "", 0
    best_key: tuple[int, int, int, str] | None = None
    best_name = ""
    best_score = 0
    for r in fns:
        if not isinstance(r, (list, tuple)) or len(r) < 5:
            continue
        name = str(r[0])
        line = int(r[1])
        length = int(r[2])
        score = int(r[3])
        key = (-score, -length, line, name)
        if best_key is None or key < best_key:
            best_key = key
            best_name = name
            best_score = score
    return best_name, best_score


def _load_tangle_maps(cid: str) -> tuple[dict[str, Any], dict[str, list[Any]]]:
    tangle = store.load_analysis(cid, "tangle")
    tangle_files = tangle.get("files") if isinstance(tangle, dict) and isinstance(tangle.get("files"), dict) else {}
    per_tangle = context.load_per_file(cid, "tangle")
    if per_tangle:
        return tangle_files, {k: v for k, v in per_tangle.items() if isinstance(v, list)}

    fallback: dict[str, list[Any]] = {}
    raw_fns = tangle.get("functions") if isinstance(tangle, dict) else None
    if isinstance(raw_fns, list):
        for r in raw_fns:
            if isinstance(r, (list, tuple)) and len(r) >= 6:
                fallback.setdefault(str(r[0]), []).append([r[1], r[2], r[3], r[4], r[5]])
    return tangle_files, fallback


def build(cid: str) -> dict[str, Any]:
    """Build the code map payload for `cid` from saved scan and analyzer files."""
    core = store.load_scan(cid)
    if not isinstance(core, dict) or not isinstance(core.get("files"), list):
        return {"files": [], "people": [], "scanned_ts": None}

    core_files = [
        row for row in core["files"]
        if isinstance(row, (list, tuple)) and len(row) >= 8 and isinstance(row[0], str)
    ]
    file_set = {row[0] for row in core_files}

    # Single pass over commits.json for last_ts and per-file who counts
    last_ts_by_file: dict[str, int] = {}
    who_counts_by_file: dict[str, dict[str, int]] = {}
    ai_names: set[str] = set()

    commits_doc = store.load_json(cid, "commits")
    raw_commits = commits_doc.get("commits") if isinstance(commits_doc, dict) else None
    if isinstance(raw_commits, list):
        for c in raw_commits:
            if not isinstance(c, dict):
                continue
            c_files = c.get("files")
            if not isinstance(c_files, list) or not c_files:
                continue
            ts = int(c.get("ts") or 0)
            person, is_ai = _commit_credit(c)
            if person and is_ai:
                ai_names.add(person)
            seen: set[str] = set()
            for entry in c_files:
                if not isinstance(entry, (list, tuple)) or len(entry) < 3:
                    continue
                fpath = str(entry[2]).replace("\\", "/")
                if fpath not in file_set or fpath in seen:
                    continue
                seen.add(fpath)
                prev = last_ts_by_file.get(fpath)
                if prev is None or ts > prev:
                    last_ts_by_file[fpath] = ts
                if person:
                    counts = who_counts_by_file.setdefault(fpath, {})
                    counts[person] = counts.get(person, 0) + 1

    dirty_exact, dirty_dirs = _dirty_matchers(core)
    tangle_files, per_tangle = _load_tangle_maps(cid)

    dups = store.load_analysis(cid, "duplicates")
    dup_by_file = dups.get("by_file") if isinstance(dups, dict) and isinstance(dups.get("by_file"), dict) else {}

    files_out: list[list[Any]] = []
    who_file_counts: dict[str, int] = {}

    for row in core_files:
        path = row[0]
        language = str(row[1])
        lines = int(row[2])
        changes_90d = int(row[6])
        todos = int(row[7])
        last_ts = last_ts_by_file.get(path)

        top_fn, fn_max = _top_fn_and_score(per_tangle.get(path))
        t_row = tangle_files.get(path)
        if isinstance(t_row, (list, tuple)) and len(t_row) >= 3:
            max_score = int(t_row[2])
        else:
            max_score = fn_max

        counts = who_counts_by_file.get(path)
        if counts:
            who = min(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0]
            who_file_counts[who] = who_file_counts.get(who, 0) + 1
        else:
            who = ""

        dirty = 1 if (path in dirty_exact or any(path.startswith(d) for d in dirty_dirs)) else 0
        dup_lines = int(dup_by_file.get(path, 0) or 0)

        files_out.append([
            path,
            language,
            lines,
            changes_90d,
            last_ts,
            max_score,
            who,
            dirty,
            todos,
            dup_lines,
            top_fn,
        ])

    people_out = [
        [name, name in ai_names]
        for name, _ in sorted(who_file_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    return {
        "files": files_out,
        "people": people_out,
        "scanned_ts": core.get("scanned_ts"),
    }
