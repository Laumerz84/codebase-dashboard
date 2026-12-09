"""Per-file history and metrics built from saved scan/analyzer JSON (CONTRACTS 11, R8, R11, R41).

Counting and contract rules (R0b, R8, R11, R41, W21-11, W21-12):
- Reads saved files only (core.json, commits.json, perfile-tangle.json / tangle.json,
  coupling.json, duplicates.json, imports.json, untested.json): zero git calls.
- Path input is normalized to forward slashes with leading "./" and "/" stripped.
- Unknown path, non-code file (absent from core["files"]), or unscanned cid returns None.
- `lines` is code lines (`core["files"][i][2]`).
- `size_series` replays `commits.json` forward oldest-first over all commits touching the path:
  `running = max(0, running + added - removed)` -> `[[ts, running], ...]`; `[]` if no commits.
- `commits` holds up to 50 newest-first rows `[h, ts, author, helper, ai, subject, added, removed]`.
- `functions` reads `context.load_per_file(cid, "tangle")` (`[[name, line, length, score, exact], ...]`)
  and returns 6-element rows `[path, name, line, length, score, exact]` sorted by
  `(-score, -length, line, name)` (falling back to `tangle["functions"]` if per-file cache is absent).
- `together` returns `coupling["by_file"].get(path, [])` 3-tuples `[other, together, strength]`.
- `dup_lines` returns `int(duplicates["by_file"].get(path, 0))` (0 when missing).
- `tests` returns sorted `untested["by_file"].get(path, [])` (R41; `[]` when missing).
- `imports` and `imported_by` are sorted unique paths derived from `imports["edges"]`.
"""
from __future__ import annotations

from typing import Any

from codestats import context, store

MAX_COMMITS_SHOWN = 50


def _norm_path(path: str) -> str:
    if not isinstance(path, str):
        return ""
    norm = path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def _find_core_file(core: dict[str, Any], norm: str) -> list[Any] | None:
    files = core.get("files")
    if not isinstance(files, list):
        return None
    for row in files:
        if isinstance(row, (list, tuple)) and len(row) >= 3 and row[0] == norm:
            return list(row)
    return None


def _file_commits_and_series(cid: str, norm: str) -> tuple[list[list[Any]], list[list[int]]]:
    commits_doc = store.load_json(cid, "commits")
    raw_commits = commits_doc.get("commits") if isinstance(commits_doc, dict) else None
    if not isinstance(raw_commits, list):
        return [], []

    matched: list[list[Any]] = []
    size_series: list[list[int]] = []
    running = 0
    for c in raw_commits:
        if not isinstance(c, dict):
            continue
        c_files = c.get("files")
        if not isinstance(c_files, list):
            continue
        added = 0
        removed = 0
        hit = False
        for entry in c_files:
            if not isinstance(entry, (list, tuple)) or len(entry) < 3:
                continue
            if _norm_path(str(entry[2])) == norm:
                hit = True
                added += int(entry[0] or 0)
                removed += int(entry[1] or 0)
        if not hit:
            continue
        ts = int(c.get("ts") or 0)
        running = max(0, running + added - removed)
        size_series.append([ts, running])
        matched.append([
            str(c.get("h") or ""),
            ts,
            str(c.get("author") or ""),
            str(c.get("helper") or ""),
            bool(c.get("ai")),
            str(c.get("subject") or ""),
            added,
            removed,
        ])

    matched.reverse()
    return matched[:MAX_COMMITS_SHOWN], size_series


def _file_functions(cid: str, norm: str) -> list[list[Any]]:
    per_tangle = context.load_per_file(cid, "tangle")
    out: list[list[Any]] = []
    if per_tangle:
        raw_fns = per_tangle.get(norm)
        if isinstance(raw_fns, list):
            for r in raw_fns:
                if not isinstance(r, (list, tuple)):
                    continue
                if len(r) == 5:
                    out.append([norm, str(r[0]), int(r[1]), int(r[2]), int(r[3]), bool(r[4])])
                elif len(r) >= 6:
                    out.append([norm, str(r[1]), int(r[2]), int(r[3]), int(r[4]), bool(r[5])])
    else:
        tangle = store.load_analysis(cid, "tangle")
        fns = tangle.get("functions") if isinstance(tangle, dict) else None
        if isinstance(fns, list):
            for r in fns:
                if isinstance(r, (list, tuple)) and len(r) >= 6 and r[0] == norm:
                    out.append([norm, str(r[1]), int(r[2]), int(r[3]), int(r[4]), bool(r[5])])

    out.sort(key=lambda r: (-r[4], -r[3], r[2], r[1]))
    return out


def _file_together(cid: str, norm: str) -> list[list[Any]]:
    coupling = store.load_analysis(cid, "coupling")
    by_file = coupling.get("by_file") if isinstance(coupling, dict) else None
    rows = by_file.get(norm) if isinstance(by_file, dict) else None
    if not isinstance(rows, list):
        return []
    return [
        [str(r[0]), int(r[1]), float(r[2])]
        for r in rows
        if isinstance(r, (list, tuple)) and len(r) >= 3
    ]


def _file_dup_lines(cid: str, norm: str) -> int:
    dups = store.load_analysis(cid, "duplicates")
    by_file = dups.get("by_file") if isinstance(dups, dict) else None
    if isinstance(by_file, dict) and norm in by_file:
        return int(by_file[norm] or 0)
    return 0


def _file_tests(cid: str, norm: str) -> list[str]:
    untested = store.load_analysis(cid, "untested")
    by_file = untested.get("by_file") if isinstance(untested, dict) else None
    rows = by_file.get(norm) if isinstance(by_file, dict) else None
    if not isinstance(rows, list):
        return []
    return sorted({str(p) for p in rows if isinstance(p, str) and p})


def _file_imports(cid: str, norm: str) -> tuple[list[str], list[str]]:
    imp = store.load_analysis(cid, "imports")
    edges = imp.get("edges") if isinstance(imp, dict) else None
    if not isinstance(edges, list):
        return [], []
    imported_by: set[str] = set()
    imports_out: set[str] = set()
    for e in edges:
        if not isinstance(e, (list, tuple)) or len(e) < 2:
            continue
        src, dst = str(e[0]), str(e[1])
        if src == norm:
            imports_out.add(dst)
        if dst == norm:
            imported_by.add(src)
    return sorted(imported_by), sorted(imports_out)


def file_history(cid: str, path: str) -> dict[str, Any] | None:
    """Return saved history and analyzer details for one code-language file, or None if unknown."""
    norm = _norm_path(path)
    if not norm:
        return None
    core = store.load_scan(cid)
    if not isinstance(core, dict):
        return None
    file_row = _find_core_file(core, norm)
    if file_row is None:
        return None

    commits_out, size_series = _file_commits_and_series(cid, norm)
    imported_by, imports_out = _file_imports(cid, norm)
    return {
        "path": norm,
        "language": str(file_row[1]),
        "lines": int(file_row[2]),
        "commits": commits_out,
        "size_series": size_series,
        "functions": _file_functions(cid, norm),
        "together": _file_together(cid, norm),
        "dup_lines": _file_dup_lines(cid, norm),
        "tests": _file_tests(cid, norm),
        "imported_by": imported_by,
        "imports": imports_out,
    }
