"""ScanContext and per-file analyzer cache helpers (CONTRACTS 4, R8).

Approved rules (R0b, R8):
- ScanContext(root, core, commits, cid=None, now=None, results=None); cid defaults to
  core["id"] (falling back to store.codebase_id(str(root))), now defaults to time.time().
- perfile-<name>.json schema: {"v": version, "files": {path: [mtime_ns, size, value]}}.
- per_file omits paths whose read_text(path) returns None or whose stat() fails.
- load_per_file(cid, name, version=None) returns {path: value}, or {} when missing or
  when version is given and does not match the saved "v".
"""
from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from codestats import store
from codestats.config import MAX_TEXT


class ScanContext:
    """Shared context passed to every analyzer during a scan."""

    def __init__(
        self,
        root: Path | str,
        core: dict[str, Any],
        commits: list[dict[str, Any]] | None = None,
        cid: str | None = None,
        now: float | None = None,
        results: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.root: Path = Path(root)
        self.core: dict[str, Any] = core
        self.commits: list[dict[str, Any]] = list(commits) if commits is not None else []
        self.cid: str = cid if cid is not None else (core.get("id") or store.codebase_id(str(self.root)))
        self.now: float = time.time() if now is None else float(now)
        self._text_cache: dict[str, str | None] = {}
        self._results: dict[str, dict[str, Any]] = (
            {k: v for k, v in results.items() if v is not None} if results is not None else {}
        )

    def read_text(self, path: str | Path) -> str | None:
        """Read a UTF-8 text file relative to root, cached for this run.

        Returns None if the file is missing, unreadable, binary (NUL in first 8192 bytes),
        or larger than config.MAX_TEXT.
        """
        rel = str(path).replace("\\", "/")
        if rel in self._text_cache:
            return self._text_cache[rel]
        full = self.root / rel
        try:
            st = full.stat()
            if not full.is_file() or st.st_size > MAX_TEXT:
                self._text_cache[rel] = None
                return None
            data = full.read_bytes()
        except OSError:
            self._text_cache[rel] = None
            return None
        if len(data) > MAX_TEXT or b"\0" in data[:8192]:
            self._text_cache[rel] = None
            return None
        text = data.decode("utf-8", errors="replace")
        self._text_cache[rel] = text
        return text

    def git(self, *args: str) -> str | None:
        """Run a read-only git command in self.root without opening a console window."""
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
            r = subprocess.run(
                ["git", "-c", "core.quotepath=false", "-C", str(self.root), *args],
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

    def per_file(
        self,
        name: str,
        version: int,
        fn: Callable[[str, str], Any],
        languages: Iterable[str] | str | None = None,
    ) -> dict[str, Any]:
        """Run fn(path, text) for each code-language file whose (mtime_ns, size) changed.

        Reuses cached values from cache/<cid>/perfile-<name>.json when the saved version
        matches and (mtime_ns, size) is unchanged. Omits files whose read_text() is None
        or whose stat() fails, drops stale entries, saves the updated cache, and returns
        {path: value}.
        """
        if languages is None:
            lang_set: set[str] | None = None
        elif isinstance(languages, str):
            lang_set = {languages}
        else:
            lang_set = set(languages)

        cache_name = f"perfile-{name}"
        loaded = store.load_json(self.cid, cache_name)
        old_files: dict[str, Any] = {}
        if isinstance(loaded, dict) and loaded.get("v") == version and isinstance(loaded.get("files"), dict):
            old_files = loaded["files"]

        new_files: dict[str, list[Any]] = {}
        out: dict[str, Any] = {}
        for entry in self.core.get("files") or []:
            if not isinstance(entry, (list, tuple)) or len(entry) < 2:
                continue
            rel = str(entry[0]).replace("\\", "/")
            lang = entry[1]
            if lang_set is not None and lang not in lang_set:
                continue
            try:
                st = (self.root / rel).stat()
            except OSError:
                continue
            mtime_ns, size = st.st_mtime_ns, st.st_size
            prev = old_files.get(rel)
            if isinstance(prev, (list, tuple)) and len(prev) >= 3 and prev[0] == mtime_ns and prev[1] == size:
                val = prev[2]
            else:
                text = self.read_text(rel)
                if text is None:
                    continue
                val = fn(rel, text)
            new_files[rel] = [mtime_ns, size, val]
            out[rel] = val

        store.save_json(self.cid, cache_name, {"v": version, "files": new_files})
        return out

    def result(self, analyzer_name: str) -> dict[str, Any] | None:
        """Return the 'data' dict produced earlier in this run, or None if missing/failed."""
        return self._results.get(analyzer_name)

    def set_result(self, analyzer_name: str, data: dict[str, Any] | None) -> None:
        """Record or clear an analyzer's result for this run."""
        if data is None:
            self._results.pop(analyzer_name, None)
        else:
            self._results[analyzer_name] = data


def load_per_file(cid: str, name: str, version: int | None = None) -> dict[str, Any]:
    """Read saved per-file values from cache/<cid>/perfile-<name>.json.

    Returns {} when the file is missing, unreadable, malformed, or its version differs.
    """
    raw = store.load_json(cid, f"perfile-{name}")
    if not isinstance(raw, dict):
        return {}
    if version is not None and raw.get("v") != version:
        return {}
    files = raw.get("files")
    if not isinstance(files, dict):
        return {}
    out: dict[str, Any] = {}
    for path, entry in files.items():
        if isinstance(entry, (list, tuple)) and len(entry) >= 3:
            out[path] = entry[2]
    return out
