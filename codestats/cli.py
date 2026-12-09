"""Command-line entry point and scheduled scan runner (CONTRACTS 12, R7, R29, R37)."""
from __future__ import annotations

import os
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

from codestats.config import PORT
from codestats.store import data_dir, load_recent


def _append_log(log_path: Path, line: str) -> None:
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if log_path.exists() and log_path.stat().st_size > 200_000:
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
            log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with log_path.open("a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def scan_all() -> None:
    """Silently scan every existing folder in recent.json, then run global rebuilds."""
    base = data_dir()
    log_path = base / "autoscan.log"
    if (base / ".build-lock").exists():
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _append_log(log_path, f"{stamp}  skipped: build in progress\n")
        return

    from codestats import brief, jobs, search, shared

    t0 = time.perf_counter()
    auto_briefs = False
    try:
        auto_briefs = bool(brief.reset_auto())
    except Exception:
        auto_briefs = False

    ok = skipped = failed = 0
    errors: list[str] = []
    for raw in load_recent():
        root = Path(raw).expanduser()
        if not root.is_dir():
            skipped += 1
            continue
        try:
            jobs.run_scan(root.resolve(), auto_briefs=auto_briefs)
            ok += 1
        except Exception as ex:
            failed += 1
            errors.append(f"{root.name}: {type(ex).__name__}: {ex}")

    for label, fn in (("shared.rebuild", shared.rebuild), ("search.rebuild_palette", search.rebuild_palette)):
        try:
            fn()
        except Exception as ex:
            errors.append(f"{label}: {type(ex).__name__}: {ex}")

    elapsed = time.perf_counter() - t0
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"{stamp}  scanned={ok} skipped={skipped} failed={failed} elapsed={elapsed:.1f}s\n"
    if errors:
        line += "".join(f"  ERR {e}\n" for e in errors)
    _append_log(log_path, line)


def _parse_args(argv: list[str]) -> tuple[bool, int, str]:
    open_browser = True
    port = PORT
    positional: list[str] = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--no-browser":
            open_browser = False
        elif a == "--port" and i + 1 < len(argv):
            port = int(argv[i + 1])
            i += 1
        elif a.startswith("--port="):
            port = int(a.split("=", 1)[1])
        else:
            positional.append(a)
        i += 1
    return open_browser, port, (positional[0] if positional else "")


class _DashboardServer(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR allows a second process to double-bind an active port,
    # defeating the single-instance OSError fallback (R29 / W05-14).
    allow_reuse_address = sys.platform != "win32"


def _maybe_open(url: str, open_browser: bool) -> None:
    if open_browser and os.environ.get("CODESTATS_DRY_OPEN") != "1":
        webbrowser.open(url)


def main() -> None:
    if "--scan-all" in sys.argv[1:]:
        scan_all()
        return

    from codestats.server import Handler

    open_browser, port, target = _parse_args(sys.argv[1:])
    url = f"http://127.0.0.1:{port}/" + (f"scan?path={quote(target)}" if target else "")
    try:
        server = _DashboardServer(("127.0.0.1", port), Handler)
    except OSError:  # already running: just open the page and exit quietly (R29)
        _maybe_open(url, open_browser)
        return

    try:
        from codestats.lobby import sync as lobby_sync

        lobby_sync.start()
    except Exception:
        pass

    # Automatically refresh any existing cached codebases written by an older analyzer version.
    try:
        from codestats import jobs, store
        from codestats.analyzers import health as health_mod

        for raw in load_recent():
            rp = Path(raw).expanduser()
            if not rp.is_dir():
                continue
            cid = store.codebase_id(str(rp.resolve()))
            hdoc = store.load_json(cid, "health")
            if isinstance(hdoc, dict) and hdoc.get("v") != health_mod.VERSION:
                jobs.enqueue(rp.resolve())
    except Exception:
        pass

    print(f"Codebase dashboard on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    if open_browser and os.environ.get("CODESTATS_DRY_OPEN") != "1":
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
