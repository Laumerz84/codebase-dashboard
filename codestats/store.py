"""Atomic JSON storage helpers for codestats (CONTRACTS 1, R4, R12, R28)."""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from codestats.config import NOT_CODE, RECENT_MAX, REPO

_VISIT_WINDOW = 1800.0  # 30 minutes, fixed (non-sliding) per R28 / W05-17
_FIRST_VISIT_LOOKBACK = 86400.0  # 24 hours per R28 / W05-17
_visit_lock = threading.Lock()
_recent_lock = threading.Lock()
_tmp_seq = itertools.count()


def data_dir() -> Path:
    env = os.environ.get("CODESTATS_DATA")
    return Path(env) if env else REPO


def codebase_id(root: str) -> str:
    return hashlib.sha1(root.lower().encode()).hexdigest()[:12]


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.{next(_tmp_seq)}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        for attempt in range(4):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.01 * (attempt + 1))
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _read_json_file(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_recent() -> list[str]:
    data = _read_json_file(data_dir() / "recent.json")
    if not isinstance(data, list):
        return []
    return [str(p) for p in data if isinstance(p, str) and p][:RECENT_MAX]


def remember(path: str) -> None:
    with _recent_lock:
        items = [path] + [p for p in load_recent() if p.lower() != path.lower()]
        try:
            _write_atomic(data_dir() / "recent.json", json.dumps(items[:RECENT_MAX], indent=1))
        except OSError:
            pass


def forget(cid: str) -> bool:
    """Remove cid from recent.json only (R28, W05-18)."""
    with _recent_lock:
        recent = load_recent()
        kept = [p for p in recent if codebase_id(p) != cid]
        if len(kept) == len(recent):
            return False
        try:
            _write_atomic(data_dir() / "recent.json", json.dumps(kept[:RECENT_MAX], indent=1))
        except OSError:
            return False
        return True


def root_for(cid: str) -> str | None:
    for p in load_recent():
        if codebase_id(p) == cid:
            return p
    return None


def summarize(core: dict) -> dict:
    langs = core.get("langs") or {}
    git_info = core.get("git") or {}
    src = core.get("src") or {}
    test = core.get("test") or {}
    src_lines = int(src.get("lines", 0))
    test_lines = int(test.get("lines", 0))
    at = float(core["scanned_ts"]) if core.get("scanned_ts") is not None else time.time()
    return {
        "at": at,
        "label": core["scanned_at"],
        "loc": sum(v["code"] for k, v in langs.items() if k not in NOT_CODE),
        "comments": sum(v["comment"] for k, v in langs.items() if k not in NOT_CODE),
        "files": core["n_files"],
        "bytes": core["bytes"],
        "src_lines": src_lines,
        "test_lines": test_lines,
        "test_ratio": round(test_lines / max(1, src_lines), 3),
        "todos": core["todo_total"],
        "deps": sum(n for _, n, _ in core.get("deps", ())),
        "commits_26w": git_info.get("commits_26w"),
        "dirty": git_info.get("dirty"),
        "ahead": git_info.get("ahead"),
    }


def record(core: dict) -> tuple[list[dict], dict | None]:
    """Save this scan to history/<cid>.json. Returns (scans oldest first, previous scan).
    Rescans within an hour replace the latest entry. Old entries are never rewritten."""
    hist_dir = data_dir() / "history"
    path = hist_dir / (codebase_id(core["root"]) + ".json")
    raw = _read_json_file(path)
    scans = raw["scans"] if isinstance(raw, dict) and isinstance(raw.get("scans"), list) else []
    cur = summarize(core)
    if scans and isinstance(scans[-1], dict) and cur["at"] - float(scans[-1].get("at", 0)) < 3600:
        scans[-1] = cur
    else:
        scans.append(cur)
    scans = scans[-200:]
    try:
        _write_atomic(path, json.dumps({"root": core["root"], "scans": scans}, indent=1))
    except OSError:
        pass
    return scans, (scans[-2] if len(scans) >= 2 else None)


def load_history(cid: str) -> list[dict]:
    raw = _read_json_file(data_dir() / "history" / f"{cid}.json")
    if isinstance(raw, dict) and isinstance(raw.get("scans"), list):
        return raw["scans"]
    return []


def save_json(cid: str, name: str, obj: Any) -> None:
    path = data_dir() / "cache" / cid / f"{name}.json"
    _write_atomic(path, json.dumps(obj, separators=(",", ":")))


def load_json(cid: str, name: str) -> dict | None:
    val = _read_json_file(data_dir() / "cache" / cid / f"{name}.json")
    return val if isinstance(val, dict) else None


def save_global(name: str, obj: Any) -> None:
    path = data_dir() / "cache" / "_global" / f"{name}.json"
    _write_atomic(path, json.dumps(obj, separators=(",", ":")))


def load_global(name: str) -> dict | None:
    val = _read_json_file(data_dir() / "cache" / "_global" / f"{name}.json")
    return val if isinstance(val, dict) else None


def load_scan(cid: str) -> dict | None:
    return load_json(cid, "core")


def load_analysis(cid: str, name: str) -> dict | None:
    doc = load_json(cid, name)
    if isinstance(doc, dict) and doc.get("ok") is True:
        data = doc.get("data")
        if isinstance(data, dict):
            return data
    return None


def code_paths(cid: str) -> frozenset[str]:
    """Return the set of code-language file paths from the last scan (R12)."""
    core = load_scan(cid)
    if not isinstance(core, dict):
        return frozenset()
    files = core.get("files")
    if not isinstance(files, list):
        return frozenset()
    return frozenset(row[0] for row in files if isinstance(row, (list, tuple)) and row and isinstance(row[0], str))


def _is_existing_dir(root: str) -> bool:
    try:
        return Path(root).is_dir()
    except OSError:
        return False


def load_cards() -> list[dict]:
    """Return one card per folder in recent.json, sorted by name (C 1.2, R28, W05-15)."""
    cards: list[dict] = []
    seen: set[str] = set()
    for root in load_recent():
        cid = codebase_id(root)
        if cid in seen:
            continue
        seen.add(cid)
        missing = not _is_existing_dir(root)
        fallback_name = Path(root).name or root
        saved = load_json(cid, "card")
        if isinstance(saved, dict):
            card = dict(saved)
            card["cid"] = cid
            card.setdefault("root", root)
            card.setdefault("name", fallback_name)
            card.setdefault("scanned_ts", None)
            card["missing"] = missing
        else:
            card = {
                "cid": cid,
                "name": fallback_name,
                "root": root,
                "scanned_ts": None,
                "missing": missing,
            }
        cards.append(card)
    cards.sort(key=lambda c: ((c.get("name") or "").lower(), c.get("cid") or ""))
    return cards


def visit() -> float:
    """Record a home-page open and return the start timestamp of the PREVIOUS visit (C 1.2, R28).

    First ever call returns now - 24 h. A visit starts at its first open and lasts 30 minutes
    from that moment (non-sliding); the first open after 30 minutes starts a new visit and
    returns the previous visit's start time.
    """
    with _visit_lock:
        now = time.time()
        path = data_dir() / "visits.json"
        raw = _read_json_file(path)
        if (
            isinstance(raw, dict)
            and isinstance(raw.get("current"), (int, float))
            and isinstance(raw.get("previous"), (int, float))
        ):
            current = float(raw["current"])
            previous = float(raw["previous"])
            if now - current > _VISIT_WINDOW:
                previous = current
                current = now
                try:
                    _write_atomic(path, json.dumps({"current": current, "previous": previous}, indent=1))
                except OSError:
                    pass
            return previous

        previous = now - _FIRST_VISIT_LOOKBACK
        current = now
        try:
            _write_atomic(path, json.dumps({"current": current, "previous": previous}, indent=1))
        except OSError:
            pass
        return previous
