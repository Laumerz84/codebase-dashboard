"""Untested hotspot analyzer (CONTRACTS 6.7, R8, R41, R42-R51).

Approved counting rules (R0b, R41, W14):
- Paths come from `ctx.core["files"]` (`[path, language, code, comment, blank, bytes,
  changes_90d, todos]`), normalized to forward slashes.
- Test files = code-language files matching `config.TEST_RE`; source files = all other
  code-language files in `ctx.core["files"]`.
- Name match (W14-7): case-insensitive exact match of `PurePosixPath(test_path).stem`
  against `test_<stem>`, `<stem>_test`, `<stem>.test`, or `<stem>.spec`, where `<stem>`
  is `PurePosixPath(source_path).stem.lower()`.
- Import-edge match (W14-11): direct `[test_path, source_path]` edges only from
  `ctx.result("imports")["edges"]` where `config.TEST_RE.search(test_path)` is true and
  `source_path` is a non-test source file; `ctx.result("imports") is None` safely falls
  back to name-matching only.
- `by_file` (R41, W14-10): `{source_path: sorted_test_paths}` for every tested source
  file (keys in sorted path order).
- `tested` and `untested` count over all non-test code-language files (including 0-line
  files).
- Hotspot score (W14-3, W14-8): computed over non-test code-language files only.
  When `is_git` is true and `max_changes > 0`:
    `0.6 * (changes_90d / max_changes) + 0.4 * (lines / (max_lines or 1))`
  Otherwise (non-git, or git with all `changes_90d == 0`):
    `lines / (max_lines or 1)`
- `untested_hot` (W14-3, W14-9): sort non-test files by `(-score, path)`, take the top
  50, keep those with no matching test and `lines > 0`, and cap at 20 as
  `[path, lines, changes_90d]`.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import PurePosixPath
from typing import Any

from codestats.config import TEST_RE
from codestats.context import ScanContext

NAME = "untested"
VERSION = 1


def analyze(ctx: ScanContext) -> dict[str, Any]:
    """Identify tested/untested source files and the top untested hotspots."""
    raw_files = ctx.core.get("files") or []
    src_files: list[tuple[str, int, int]] = []
    tests_by_stem: dict[str, list[str]] = defaultdict(list)

    for entry in raw_files:
        if not isinstance(entry, (list, tuple)) or len(entry) < 7:
            continue
        path = str(entry[0]).replace("\\", "/")
        lines = int(entry[2])
        changes_90d = int(entry[6])
        if TEST_RE.search(path):
            stem = PurePosixPath(path).stem.lower()
            if stem:
                tests_by_stem[stem].append(path)
        else:
            src_files.append((path, lines, changes_90d))

    src_files.sort(key=lambda item: item[0])
    src_path_set = {path for path, _, _ in src_files}

    # Direct import edges from test files to source files (W14-11).
    import_tests: dict[str, set[str]] = defaultdict(set)
    imports_data = ctx.result("imports")
    if isinstance(imports_data, dict):
        for edge in imports_data.get("edges") or []:
            if not isinstance(edge, (list, tuple)) or len(edge) < 2:
                continue
            src = str(edge[0]).replace("\\", "/")
            dst = str(edge[1]).replace("\\", "/")
            if dst in src_path_set and TEST_RE.search(src):
                import_tests[dst].add(src)

    # Combine name-matched tests and direct-import tests per source file (W14-7, W14-10, R41).
    by_file: dict[str, list[str]] = {}
    for path, _, _ in src_files:
        matched: set[str] = set()
        stem = PurePosixPath(path).stem.lower()
        if stem:
            for candidate in (f"test_{stem}", f"{stem}_test", f"{stem}.test", f"{stem}.spec"):
                if candidate in tests_by_stem:
                    matched.update(tests_by_stem[candidate])
        if path in import_tests:
            matched.update(import_tests[path])
        if matched:
            by_file[path] = sorted(matched)

    tested_count = len(by_file)
    untested_count = len(src_files) - tested_count

    if not src_files:
        return {
            "untested_hot": [],
            "tested": 0,
            "untested": 0,
            "by_file": {},
        }

    # Hotspot score over non-test code-language files only (W14-3, W14-8).
    is_git = bool(ctx.core.get("is_git"))
    max_changes = max(changes for _, _, changes in src_files)
    max_lines = max(lines for _, lines, _ in src_files) or 1
    use_git_score = is_git and max_changes > 0

    scored: list[tuple[float, str, int, int]] = []
    for path, lines, changes in src_files:
        if use_git_score:
            score = 0.6 * (changes / max_changes) + 0.4 * (lines / max_lines)
        else:
            score = lines / max_lines
        scored.append((score, path, lines, changes))

    scored.sort(key=lambda item: (-item[0], item[1]))
    top50 = scored[:50]

    # Top 20 untested non-empty files from the top 50 hotspots (W14-9).
    untested_hot: list[list[Any]] = [
        [path, lines, changes]
        for _, path, lines, changes in top50
        if path not in by_file and lines > 0
    ][:20]

    return {
        "untested_hot": untested_hot,
        "tested": tested_count,
        "untested": untested_count,
        "by_file": by_file,
    }
