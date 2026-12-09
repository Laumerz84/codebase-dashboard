"""Background scan queue and full scan pipeline (CONTRACTS 12, R6, R29)."""
from __future__ import annotations

import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

from codestats import store

_lock = threading.Lock()
_cond = threading.Condition(_lock)
_queue: deque[tuple[str, str, str]] = deque()  # (data_key, cid, root_str)
_jobs: dict[tuple[str, str], dict[str, Any]] = {}  # (data_key, cid) -> status dict
_current_name: str | None = None
_finishing: bool = False
_finishing_dkey: str | None = None
_worker_thread: threading.Thread | None = None


def _data_key() -> str:
    return str(store.data_dir())


def _saved_scanned_ts(cid: str) -> float | None:
    card = store.load_json(cid, "card")
    if isinstance(card, dict) and card.get("scanned_ts") is not None:
        return float(card["scanned_ts"])
    core = store.load_scan(cid)
    if isinstance(core, dict) and core.get("scanned_ts") is not None:
        return float(core["scanned_ts"])
    return None


def _run_scan_steps(
    root: str | Path,
    auto_briefs: bool = False,
    on_step: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run the full scan pipeline in R6 order and return core."""
    from codestats import analyzers, brief, digest, gitlog, scanner
    from codestats.context import ScanContext

    def step(label: str) -> None:
        if on_step is not None:
            on_step(label)

    root_path = Path(root).expanduser().resolve()
    cid = store.codebase_id(str(root_path))

    # 1. Scan with file cache
    step("Scanning files")
    raw_fc = store.load_json(cid, "filecache")
    file_cache: dict[str, Any] = raw_fc if isinstance(raw_fc, dict) else {}
    core = scanner.scan(root_path, file_cache=file_cache)
    core.setdefault("id", cid)
    if core.get("scanned_ts") is None:
        core["scanned_ts"] = time.time()

    # 2. Save core and filecache
    store.save_json(cid, "core", core)
    store.save_json(cid, "filecache", file_cache)

    # 3. Load commits
    step("Reading git history")
    prev_commits = store.load_json(cid, "commits")
    commits_doc = gitlog.load_commits(root_path, prev=prev_commits)

    # 4. Save commits
    store.save_json(cid, "commits", commits_doc)

    # 5. Build ScanContext
    commits_list = commits_doc.get("commits", []) if isinstance(commits_doc, dict) else []
    ctx = ScanContext(root_path, core, commits_list, cid=cid)

    # 6. Run analyzers
    results = analyzers.run_all(ctx, on_step=lambda name: step(f"Analyzing {name}"))

    # 7. Record history snapshot
    step("Saving summary")
    store.record(core)

    # 8. Build card
    card = digest.build(ctx, results)

    # 9. Save card
    store.save_json(cid, "card", card)

    # 10. Optional automatic briefings
    if auto_briefs:
        step("Writing briefings")
        brief.maybe_auto(ctx)

    return core


def run_scan(root: str | Path, auto_briefs: bool = False) -> dict[str, Any]:
    """Execute the full scan pipeline for root and return core (R6 order)."""
    root_path = Path(root).expanduser().resolve()
    cid = store.codebase_id(str(root_path))
    dkey = _data_key()
    core = _run_scan_steps(root_path, auto_briefs=auto_briefs)
    new_ts = float(core["scanned_ts"]) if core.get("scanned_ts") is not None else time.time()
    with _lock:
        existing = _jobs.get((dkey, cid))
        if existing is not None and existing.get("state") in ("idle", "error"):
            _jobs[(dkey, cid)] = {
                "state": "idle",
                "step": "",
                "since": time.time(),
                "error": None,
                "scanned_ts": new_ts,
            }
    return core


def _run_rebuilds() -> None:
    from codestats import search, shared

    try:
        shared.rebuild()
    except Exception:
        pass
    try:
        search.rebuild_palette()
    except Exception:
        pass


def _worker_loop() -> None:
    global _current_name, _finishing, _finishing_dkey
    need_rebuild = False
    while True:
        with _lock:
            while not _queue:
                _cond.wait()
            dkey, cid, root_str = _queue.popleft()
            name = Path(root_str).name or root_str
            _current_name = name
            prev_ts = _jobs.get((dkey, cid), {}).get("scanned_ts")
            _jobs[(dkey, cid)] = {
                "state": "scanning",
                "step": "Scanning files",
                "since": time.time(),
                "error": None,
                "scanned_ts": prev_ts,
            }

        def set_step(label: str, _dk: str = dkey, _cid: str = cid) -> None:
            with _lock:
                st = _jobs.get((_dk, _cid))
                if st is not None and st["state"] == "scanning":
                    st["step"] = label

        scan_err: str | None = None
        new_ts: float | None = prev_ts
        try:
            core = _run_scan_steps(Path(root_str), auto_briefs=False, on_step=set_step)
            new_ts = float(core["scanned_ts"]) if core.get("scanned_ts") is not None else time.time()
        except Exception as ex:
            scan_err = f"{type(ex).__name__}: {ex}"

        run_rebuilds_now = False
        with _lock:
            if scan_err is None:
                _jobs[(dkey, cid)] = {
                    "state": "idle",
                    "step": "",
                    "since": time.time(),
                    "error": None,
                    "scanned_ts": new_ts,
                }
                need_rebuild = True
            else:
                _jobs[(dkey, cid)] = {
                    "state": "error",
                    "step": "",
                    "since": time.time(),
                    "error": scan_err,
                    "scanned_ts": prev_ts,
                }
            if not _queue:
                if need_rebuild:
                    _finishing = True
                    _finishing_dkey = dkey
                    _current_name = "Finishing up"
                    need_rebuild = False
                    run_rebuilds_now = True
                else:
                    _current_name = None

        if run_rebuilds_now:
            _run_rebuilds()
            with _lock:
                _finishing = False
                _finishing_dkey = None
                if not _queue:
                    _current_name = None


def _ensure_worker_locked() -> None:
    global _worker_thread
    if _worker_thread is None or not _worker_thread.is_alive():
        _worker_thread = threading.Thread(target=_worker_loop, name="codestats-jobs", daemon=True)
        _worker_thread.start()


def enqueue(root: str | Path) -> str:
    """Queue a background scan for root; no-op if already queued or scanning. Returns cid."""
    root_path = Path(root).expanduser().resolve()
    root_str = str(root_path)
    cid = store.codebase_id(root_str)
    dkey = _data_key()
    saved_ts = _saved_scanned_ts(cid)
    with _lock:
        existing = _jobs.get((dkey, cid))
        if existing is not None and existing["state"] in ("queued", "scanning"):
            return cid
        prev_ts = existing["scanned_ts"] if existing is not None and existing.get("scanned_ts") is not None else saved_ts
        _jobs[(dkey, cid)] = {
            "state": "queued",
            "step": "Queued",
            "since": time.time(),
            "error": None,
            "scanned_ts": prev_ts,
        }
        _queue.append((dkey, cid, root_str))
        _ensure_worker_locked()
        _cond.notify()
    return cid


def status(cid: str) -> dict[str, Any]:
    """Return the status dict for a single codebase id."""
    dkey = _data_key()
    with _lock:
        st = _jobs.get((dkey, cid))
        if st is not None:
            return dict(st)
    return {
        "state": "idle",
        "step": "",
        "since": None,
        "error": None,
        "scanned_ts": _saved_scanned_ts(cid),
    }


def status_all() -> dict[str, Any]:
    """Return status for all recent codebases plus queue counters (CONTRACTS 12, R29)."""
    dkey = _data_key()
    with _lock:
        snap = {cid: dict(st) for (dk, cid), st in _jobs.items() if dk == dkey}
        queued_n = sum(1 for st in snap.values() if st["state"] == "queued")
        scanning_n = sum(1 for st in snap.values() if st["state"] == "scanning")
        finishing_here = _finishing and _finishing_dkey == dkey
        finishing_n = 1 if (finishing_here and scanning_n == 0) else 0
        active = queued_n + scanning_n + finishing_n
        current = _current_name if (scanning_n > 0 or finishing_here) else None

    jobs_map: dict[str, dict[str, Any]] = {}
    for raw in store.load_recent():
        cid = store.codebase_id(raw)
        if cid in snap:
            jobs_map[cid] = snap[cid]
        else:
            jobs_map[cid] = {
                "state": "idle",
                "step": "",
                "since": None,
                "error": None,
                "scanned_ts": _saved_scanned_ts(cid),
            }
    for cid, st in snap.items():
        if cid not in jobs_map and st["state"] in ("queued", "scanning"):
            jobs_map[cid] = st

    return {
        "jobs": jobs_map,
        "active": active,
        "current": current,
        "queued": queued_n,
    }
