"""Full-text code search and Ctrl+K palette index (CONTRACTS 9, R39, W19-7..W19-12).

Approved rules (R0b / R39 / W19-7..W19-12):
- search(q, scope="all", limit=200):
  * Plain text, case-insensitive. Queries with len(q.strip()) < 2 (or containing NUL/newline)
    return no groups.
  * scope == "" or scope == "all" searches all remembered folders; a specific cid searches
    only that folder; an unknown cid returns no groups. Missing folders are skipped.
  * Up to 8 codebases are searched concurrently.
  * Git repositories (core["is_git"] when core.json exists, else (root / ".git").exists())
    run: git -C <root> --no-optional-locks -c core.quotepath=false grep -n -I -i -F --untracked -e <q>
    with a 10 s timeout and CREATE_NO_WINDOW. All non-binary matches are kept (including
    tracked/untracked non-code files).
  * Non-git folders scan the code-language files listed in core["files"] (skipped if no
    core.json exists yet; skips files over MAX_TEXT or containing NUL in the first 8192 bytes).
  * Per-codebase hit cap is 50; additional matches increment "more". Line numbers are 1-based ints.
  * Line clipping (max 200 chars): lines <= 200 chars are kept whole; longer lines whose first
    case-insensitive match starts past index 180 use a centered 200-char window with "…";
    otherwise the prefix line[:200] is used.
  * Groups with >= 1 hit are sorted by total hits (len(hits) + more) descending, then codebase
    name ascending (case-insensitive), then cid.
  * Global limit caps total returned hits across sorted groups; truncated hits are added to
    that group's "more", and groups left with 0 hits are omitted.
- rebuild_palette():
  * Saves {"items": [[kind, label, sub, url], ...]} via store.save_global("palette", ...) and
    returns it.
  * Codebases come from store.load_recent(), deduplicated by cid and sorted by (name.lower(), cid).
  * Item order: codebase, page, feature, part, file.
  * Global pages (/, /search, /parts, /shared, /lobbies, /settings) have sub="Global".
  * Per-codebase pages cover ui.TABS only ("overview" -> /c/<cid>, others -> /c/<cid>/<tab>)
    with label from ui.TAB_LABELS and sub=codebase name.
  * Features and reusable parts come from brief.load(cid)["about"]["data"], linking to /c/<cid>.
  * Files come from each codebase's core["files"], max 50,000 total (round-robin across
    codebases when total exceeds 50,000).
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

from codestats import brief, config, store, ui

_PER_CODEBASE_CAP = 50
_MAX_WORKERS = 8
_GREP_TIMEOUT = 10.0
_MAX_TEXT_LEN = 200
_WINDOW_THRESHOLD = 180
_MAX_PALETTE_FILES = 50_000

_GLOBAL_PAGES: tuple[tuple[str, str], ...] = (
    ("Home", "/"),
    ("Search", "/search"),
    ("Parts bin", "/parts"),
    ("Shared code", "/shared"),
    ("Lobbies", "/lobbies"),
    ("Settings", "/settings"),
)


def _clip_line(raw_line: str, q_lower: str) -> str:
    """Clip a matching line to at most 200 characters, keeping late matches visible (W19-8)."""
    line = raw_line.rstrip("\r\n")
    if len(line) <= _MAX_TEXT_LEN:
        return line
    idx = line.lower().find(q_lower)
    if idx == -1 or idx <= _WINDOW_THRESHOLD:
        return line[:_MAX_TEXT_LEN]
    idx = min(idx, max(0, len(line) - 1))
    # Center a window around the match, keeping total length <= 200 including ellipsis char(s).
    center = idx + len(q_lower) // 2
    start = max(0, center - 99)
    if idx < start:
        start = idx
    if len(line) - start <= _MAX_TEXT_LEN - 1:
        start = max(0, len(line) - (_MAX_TEXT_LEN - 1))
        if idx < start:
            start = idx
        end = min(len(line), start + _MAX_TEXT_LEN - 1)
        if end < len(line):
            return "\u2026" + line[start : start + _MAX_TEXT_LEN - 2] + "\u2026"
        return "\u2026" + line[start:end]
    end = start + (_MAX_TEXT_LEN - 2)
    return "\u2026" + line[start:end] + "\u2026"


def _kill_proc(proc: subprocess.Popen[str]) -> None:
    try:
        proc.kill()
    except OSError:
        pass


def _search_git(root: Path, q: str, q_lower: str) -> tuple[list[list], int]:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    cmd = [
        "git",
        "-C",
        str(root),
        "--no-optional-locks",
        "-c",
        "core.quotepath=false",
        "grep",
        "-n",
        "-I",
        "-i",
        "-F",
        "--untracked",
        "-e",
        q,
    ]
    hits: list[list] = []
    more = 0
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
        )
    except OSError:
        return hits, more

    timer = threading.Timer(_GREP_TIMEOUT, _kill_proc, args=(proc,))
    timer.daemon = True
    timer.start()
    try:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.rstrip("\r\n")
            parts = line.split(":", 2)
            if len(parts) != 3:
                continue
            rel, lineno_s, text = parts
            if not lineno_s.isdigit():
                continue
            if len(hits) < _PER_CODEBASE_CAP:
                hits.append([rel.replace("\\", "/"), int(lineno_s), _clip_line(text, q_lower)])
            else:
                more += 1
    except OSError:
        pass
    finally:
        timer.cancel()
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass
        try:
            proc.wait(timeout=2.0)
        except (OSError, subprocess.TimeoutExpired):
            _kill_proc(proc)
            try:
                proc.wait(timeout=1.0)
            except (OSError, subprocess.TimeoutExpired):
                pass
    return hits, more


def _search_plain(root: Path, core: dict | None, q_lower: str) -> tuple[list[list], int]:
    if not isinstance(core, dict):
        return [], 0
    files = core.get("files")
    if not isinstance(files, list):
        return [], 0
    hits: list[list] = []
    more = 0
    for row in files:
        if not isinstance(row, (list, tuple)) or not row or not isinstance(row[0], str):
            continue
        rel = row[0].replace("\\", "/")
        fpath = root / rel
        try:
            if not fpath.is_file() or fpath.stat().st_size > config.MAX_TEXT:
                continue
            data = fpath.read_bytes()
        except OSError:
            continue
        if b"\x00" in data[:8192]:
            continue
        text = data.decode("utf-8", errors="replace")
        for lineno, raw_line in enumerate(text.splitlines(), 1):
            if q_lower in raw_line.lower():
                if len(hits) < _PER_CODEBASE_CAP:
                    hits.append([rel, lineno, _clip_line(raw_line, q_lower)])
                else:
                    more += 1
    return hits, more


def _search_one(cid: str, root_str: str, q: str, q_lower: str) -> dict | None:
    root = Path(root_str)
    try:
        if not root.is_dir():
            return None
    except OSError:
        return None
    core = store.load_scan(cid)
    if isinstance(core, dict) and "is_git" in core:
        is_git = bool(core["is_git"])
    else:
        try:
            is_git = (root / ".git").exists()
        except OSError:
            is_git = False
    if is_git:
        hits, more = _search_git(root, q, q_lower)
    else:
        hits, more = _search_plain(root, core, q_lower)
    if not hits:
        return None
    name = (core.get("name") if isinstance(core, dict) and isinstance(core.get("name"), str) else None) or (root.name or root_str)
    return {"cid": cid, "name": name, "hits": hits, "more": more}


def _recent_targets(scope: str) -> list[tuple[str, str]]:
    if not scope or scope == "all":
        targets: list[tuple[str, str]] = []
        seen: set[str] = set()
        for root in store.load_recent():
            cid = store.codebase_id(root)
            if cid in seen:
                continue
            seen.add(cid)
            targets.append((cid, root))
        return targets
    root = store.root_for(scope)
    if root is None:
        return []
    return [(scope, root)]


def search(q: str, scope: str = "all", limit: int = 200) -> dict:
    """Search plain text across all or one codebase (CONTRACTS 9, R39, W19-7..W19-12)."""
    t0 = time.perf_counter()
    q_str = "" if q is None else str(q)
    if len(q_str.strip()) < 2 or "\x00" in q_str or "\n" in q_str or "\r" in q_str:
        return {"q": q_str, "seconds": round(time.perf_counter() - t0, 3), "groups": []}

    targets = _recent_targets("" if scope is None else str(scope))
    if not targets:
        return {"q": q_str, "seconds": round(time.perf_counter() - t0, 3), "groups": []}

    q_lower = q_str.lower()
    raw_groups: list[dict] = []
    if len(targets) == 1:
        g = _search_one(targets[0][0], targets[0][1], q_str, q_lower)
        if g is not None:
            raw_groups.append(g)
    else:
        workers = min(_MAX_WORKERS, len(targets))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_search_one, cid, root, q_str, q_lower) for cid, root in targets]
            for fut in futs:
                try:
                    g = fut.result()
                except Exception:
                    g = None
                if g is not None:
                    raw_groups.append(g)

    raw_groups.sort(key=lambda g: (-(len(g["hits"]) + g["more"]), g["name"].lower(), g["cid"]))

    cap = max(0, int(limit)) if limit is not None else None
    groups: list[dict] = []
    remaining = cap
    for g in raw_groups:
        if remaining is not None:
            if remaining <= 0:
                break
            if len(g["hits"]) > remaining:
                dropped = len(g["hits"]) - remaining
                g = {
                    "cid": g["cid"],
                    "name": g["name"],
                    "hits": g["hits"][:remaining],
                    "more": g["more"] + dropped,
                }
                remaining = 0
            else:
                remaining -= len(g["hits"])
        groups.append(g)

    return {
        "q": q_str,
        "seconds": round(time.perf_counter() - t0, 3),
        "groups": groups,
    }


def _sorted_codebases() -> list[tuple[str, str, str]]:
    seen: set[str] = set()
    rows: list[tuple[str, str, str]] = []
    for root in store.load_recent():
        cid = store.codebase_id(root)
        if cid in seen:
            continue
        seen.add(cid)
        name = Path(root).name or root
        rows.append((cid, name, root))
    rows.sort(key=lambda r: (r[1].lower(), r[0]))
    return rows


def _collect_file_items(codebases: list[tuple[str, str, str]], max_files: int) -> list[list[str]]:
    per_cb: list[tuple[str, str, list[str]]] = []
    total = 0
    for cid, name, _root in codebases:
        core = store.load_scan(cid)
        if not isinstance(core, dict):
            continue
        files = core.get("files")
        if not isinstance(files, list) or not files:
            continue
        paths = [row[0].replace("\\", "/") for row in files if isinstance(row, (list, tuple)) and row and isinstance(row[0], str)]
        if paths:
            per_cb.append((cid, name, paths))
            total += len(paths)

    if total <= max_files:
        out: list[list[str]] = []
        for cid, name, paths in per_cb:
            prefix = f"/c/{cid}/file?path="
            for path in paths:
                out.append(["file", path, name, prefix + quote(path, safe="/")])
        return out

    # Round-robin across codebases when total files exceed max_files (W19-11).
    out = []
    cursors = [0] * len(per_cb)
    active = list(range(len(per_cb)))
    while active and len(out) < max_files:
        next_active: list[int] = []
        for idx in active:
            if len(out) >= max_files:
                break
            cid, name, paths = per_cb[idx]
            pos = cursors[idx]
            path = paths[pos]
            out.append(["file", path, name, f"/c/{cid}/file?path={quote(path, safe='/')}"])
            pos += 1
            cursors[idx] = pos
            if pos < len(paths):
                next_active.append(idx)
        active = next_active
    return out


def rebuild_palette() -> dict:
    """Build and save cache/_global/palette.json (CONTRACTS 9, R25, R39, W19-11)."""
    codebases = _sorted_codebases()
    cb_items: list[list[str]] = []
    page_items: list[list[str]] = [["page", label, "Global", url] for label, url in _GLOBAL_PAGES]
    feat_items: list[list[str]] = []
    part_items: list[list[str]] = []

    tab_labels = getattr(ui, "TAB_LABELS", {})
    for cid, name, root in codebases:
        cb_url = f"/c/{cid}"
        cb_items.append(["codebase", name, root, cb_url])
        for tab in ui.TABS:
            label = tab_labels.get(tab, tab.capitalize())
            url = cb_url if tab == "overview" else f"{cb_url}/{tab}"
            page_items.append(["page", label, name, url])

        try:
            loaded = brief.load(cid)
        except Exception:
            loaded = None
        about = loaded.get("about") if isinstance(loaded, dict) else None
        data = about.get("data") if isinstance(about, dict) else None
        if isinstance(data, dict):
            features = data.get("features")
            if isinstance(features, list):
                for feat in features:
                    if not isinstance(feat, dict):
                        continue
                    fname = str(feat.get("name") or "").strip()
                    fwhat = str(feat.get("what") or "").strip()
                    if fname:
                        sub = f"{name} \u00b7 {fwhat}" if fwhat else name
                        feat_items.append(["feature", fname, sub, cb_url])
            parts = data.get("reusable_parts")
            if isinstance(parts, list):
                for part in parts:
                    if not isinstance(part, dict):
                        continue
                    pname = str(part.get("name") or "").strip()
                    pwhere = str(part.get("where") or "").strip()
                    if pname:
                        sub = f"{name} \u00b7 {pwhere}" if pwhere else name
                        part_items.append(["part", pname, sub, cb_url])

    file_items = _collect_file_items(codebases, _MAX_PALETTE_FILES)
    doc = {"items": cb_items + page_items + feat_items + part_items + file_items}
    store.save_global("palette", doc)
    return doc
