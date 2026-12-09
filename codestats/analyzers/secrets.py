"""Possible secrets and large git history blobs analyzer (CONTRACTS 6.6, R8, R38, W13).

Counting and detection rules (R0b, R38, W13-10..W13-15):
- Imports SECRET_PATTERNS, has_secret, and redact_lines from codestats.config (R38),
  including W13-10 leading/trailing boundary guards on sk-, AKIA, gh[pousr]_, xox[baprs]-.
- Files scanned: git-tracked files (`git ls-files -z`) for repositories, or every file
  from os.walk skipping SKIP_DIRS and dot-directories for non-repositories; SKIP_DIRS
  are also skipped for git-tracked files (W13-15). Only text files up to MAX_TEXT
  (via ctx.read_text) are scanned for content patterns.
- Tracked .env file (W13-12): git repositories only; basename matching `.env` or
  `.env.*` other than `.env.example` / `.env.sample` (case-insensitive) in any subfolder;
  emitted as [path, 0, "Tracked .env file", ""]. Contents are still scanned for the 6
  content patterns.
- Mask format (W13-13): `f"{val[:4]}\\u2026({len(val)})"` (Unicode ellipsis + length in
  parentheses). For "Password or key in code", mask and case-insensitive exclusions
  (`example`, `xxxx`, `your`, `changeme`, `<`, `{`, `$`, or one repeated character) apply
  to the quoted value (group 2); this pattern is skipped on any line where a more
  specific pattern already matched.
- Raw secret values are NEVER returned, saved, cached, or logged (PLAN rule 11).
  Per-file cache (`perfile-secrets.json`) stores only masked `[line, kind, mask]` rows.
- `findings`: sorted by `(path, line, kind)`, capped at 200 (W13-15).
- `big_blobs` (W13-14): None for non-repositories or when the repository has > 200,000
  objects (`git count-objects -v` count + in-pack > 200,000, or > 200,000 objects seen).
  Otherwise the top 10 reachable blobs with uncompressed `%(objectsize)` > 5 * 1024 * 1024,
  keeping distinct reachable blob OIDs sorted by `(-bytes, path)`.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from codestats import store
from codestats.config import MAX_TEXT, SECRET_PATTERNS, SKIP_DIRS, has_secret, redact_lines
from codestats.context import ScanContext

NAME = "secrets"
VERSION = 1

_PASSWORD_KIND = "Password or key in code"
_ENV_KIND = "Tracked .env file"
_EXCLUDED_ENV_NAMES = frozenset({".env.example", ".env.sample"})
_EXCLUDED_TOKENS = ("example", "xxxx", "your", "changeme", "<", "{", "$")

MAX_FINDINGS = 200
BIG_BLOB_BYTES = 5 * 1024 * 1024
MAX_GIT_OBJECTS = 200_000
MAX_BIG_BLOBS = 10

_SPECIFIC_PATTERNS = [(kind, pat) for kind, pat in SECRET_PATTERNS if kind != _PASSWORD_KIND]
_PASSWORD_PATTERNS = [(kind, pat) for kind, pat in SECRET_PATTERNS if kind == _PASSWORD_KIND]

__all__ = ["NAME", "VERSION", "analyze", "has_secret", "redact_lines"]


def _mask(secret: str) -> str:
    return f"{secret[:4]}\u2026({len(secret)})"


def _is_excluded_value(val: str) -> bool:
    low = val.lower()
    if any(tok in low for tok in _EXCLUDED_TOKENS):
        return True
    return len(set(val)) <= 1


def _is_tracked_env_file(rel: str) -> bool:
    name = Path(rel).name.lower()
    if name == ".env":
        return True
    return name.startswith(".env.") and name not in _EXCLUDED_ENV_NAMES


def _scan_text(text: str) -> list[list[Any]]:
    """Return masked `[line, kind, mask]` findings for one file's text."""
    out: list[list[Any]] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        matched_specific = False
        for kind, pat in _SPECIFIC_PATTERNS:
            for m in pat.finditer(line):
                out.append([lineno, kind, _mask(m.group(0))])
                matched_specific = True
        if matched_specific:
            continue
        for kind, pat in _PASSWORD_PATTERNS:
            for m in pat.finditer(line):
                val = m.group(2)
                if not _is_excluded_value(val):
                    out.append([lineno, kind, _mask(val)])
    return out


def _list_candidate_files(ctx: ScanContext, is_git: bool) -> list[str]:
    """Return sorted relative forward-slash paths to inspect."""
    rels: list[str] = []
    if is_git:
        out = ctx.git("ls-files", "-z")
        if out is None:
            return []
        for raw in out.split("\0"):
            if not raw:
                continue
            rel = raw.replace("\\", "/")
            parts = rel.split("/")[:-1]
            if any(p in SKIP_DIRS for p in parts):
                continue
            if (ctx.root / rel).is_file():
                rels.append(rel)
    else:
        for dirpath, dirnames, filenames in os.walk(ctx.root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
            dp = Path(dirpath)
            for fn in sorted(filenames):
                full = dp / fn
                if full.is_file():
                    rels.append(full.relative_to(ctx.root).as_posix())
    rels.sort()
    return rels


def _big_blobs(ctx: ScanContext, is_git: bool) -> list[list[Any]] | None:
    """Find up to 10 largest reachable git blobs strictly over 5 MiB."""
    if not is_git:
        return None
    counts_out = ctx.git("count-objects", "-v")
    if counts_out is None:
        return None
    loose = in_pack = 0
    for ln in counts_out.splitlines():
        if ln.startswith("count:"):
            try:
                loose = int(ln.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif ln.startswith("in-pack:"):
            try:
                in_pack = int(ln.split(":", 1)[1].strip())
            except ValueError:
                pass
    if loose + in_pack > MAX_GIT_OBJECTS:
        return None

    cat_out = ctx.git(
        "cat-file",
        "--batch-all-objects",
        "--batch-check=%(objecttype) %(objectsize) %(objectname)",
    )
    if cat_out is None:
        return None

    large: dict[str, int] = {}
    seen = 0
    for ln in cat_out.splitlines():
        if not ln:
            continue
        seen += 1
        if seen > MAX_GIT_OBJECTS:
            return None
        parts = ln.split()
        if len(parts) < 3 or parts[0] != "blob":
            continue
        try:
            size = int(parts[1])
        except ValueError:
            continue
        if size > BIG_BLOB_BYTES:
            large[parts[2]] = size

    if not large:
        return []

    rev_out = ctx.git("rev-list", "--objects", "--all")
    if rev_out is None:
        return []

    found: list[tuple[str, int]] = []
    seen_oids: set[str] = set()
    for ln in rev_out.splitlines():
        parts = ln.split(" ", 1)
        if len(parts) != 2:
            continue
        oid, path = parts[0], parts[1]
        if oid in large and oid not in seen_oids and path:
            seen_oids.add(oid)
            found.append((path.replace("\\", "/"), large[oid]))

    found.sort(key=lambda item: (-item[1], item[0]))
    return [[path, size] for path, size in found[:MAX_BIG_BLOBS]]


def analyze(ctx: ScanContext) -> dict[str, Any]:
    """Scan tracked/listed text files for secret patterns and git history for >5 MiB blobs."""
    is_git = bool(ctx.core.get("is_git"))
    paths = _list_candidate_files(ctx, is_git)

    cache_name = f"perfile-{NAME}"
    loaded = store.load_json(ctx.cid, cache_name)
    old_files: dict[str, Any] = {}
    if isinstance(loaded, dict) and loaded.get("v") == VERSION and isinstance(loaded.get("files"), dict):
        old_files = loaded["files"]

    new_files: dict[str, list[Any]] = {}
    findings: list[list[Any]] = []

    for rel in paths:
        if is_git and _is_tracked_env_file(rel):
            findings.append([rel, 0, _ENV_KIND, ""])

        full = ctx.root / rel
        try:
            st = full.stat()
        except OSError:
            continue
        mtime_ns, size = st.st_mtime_ns, st.st_size
        if size > MAX_TEXT:
            continue

        prev = old_files.get(rel)
        if isinstance(prev, (list, tuple)) and len(prev) >= 3 and prev[0] == mtime_ns and prev[1] == size:
            file_hits = prev[2]
        else:
            text = ctx.read_text(rel)
            if text is None:
                new_files[rel] = [mtime_ns, size, []]
                continue
            file_hits = _scan_text(text)

        new_files[rel] = [mtime_ns, size, file_hits]
        for row in file_hits:
            if isinstance(row, (list, tuple)) and len(row) >= 3:
                findings.append([rel, row[0], row[1], row[2]])

    store.save_json(ctx.cid, cache_name, {"v": VERSION, "files": new_files})

    findings.sort(key=lambda r: (r[0], r[1], r[2]))
    return {
        "findings": findings[:MAX_FINDINGS],
        "big_blobs": _big_blobs(ctx, is_git),
    }
