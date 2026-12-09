"""HTTP request handler and routing for Codebase Dashboard."""
from __future__ import annotations

import importlib
import inspect
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from codestats import jobs, settings, store
from codestats.config import REPO

_STATIC_RE = re.compile(r"^[a-z_]+\.(css|js)$")
_AUTO_RESCAN_AGE = 900.0  # 15 minutes
_MAX_POST_BYTES = 2 * 1024 * 1024
_VALID_RANGES = ("30", "90", "365", "all")

_SIMPLE_CODEBASE_PAGES = {
    "map",
    "timelapse",
    "activity",
    "risks",
    "graph",
    "stats",
    "loose",
    "lobby",
}
_GLOBAL_PAGES = {"parts", "shared", "lobbies", "settings"}

_lobby_lock = threading.Lock()
_lobby_started = False

_brief_lock = threading.Lock()
_brief_inflight: set[tuple[str, str]] = set()


def _mod(name: str):
    return importlib.import_module(name)


def _page(name: str):
    return importlib.import_module(f"codestats.pages.{name}")


def start_lobby() -> None:
    """Start the background lobby sync thread once per server process."""
    global _lobby_started
    with _lobby_lock:
        if _lobby_started:
            return
        _lobby_started = True
    try:
        _mod("codestats.lobby.sync").start()
    except Exception:
        pass


def make_server(port: int) -> ThreadingHTTPServer:
    """Bind the local HTTP server and start the lobby background thread."""
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    start_lobby()
    return srv


def _q1(qs: dict[str, list[str]], key: str, default: str = "") -> str:
    vals = qs.get(key)
    return vals[0] if vals else default


def _maybe_auto_rescan(cid: str, root: str) -> None:
    """Enqueue a scan when missing/stale (>15 min) and idle; skip missing folders (R28)."""
    try:
        if not Path(root).is_dir():
            return
    except OSError:
        return
    st = jobs.status(cid) or {}
    if st.get("state") != "idle":
        return
    core = store.load_scan(cid)
    if core is None:
        jobs.enqueue(root)
        return
    scanned_ts = core.get("scanned_ts")
    if not isinstance(scanned_ts, (int, float)) or (time.time() - float(scanned_ts)) > _AUTO_RESCAN_AGE:
        jobs.enqueue(root)


def _call_lobby_view(cid: str | None = None, *, watching: bool = False) -> dict:
    """Call lobby.sync.view / view_all, passing watching=True if supported (R35)."""
    sync_mod = _mod("codestats.lobby.sync")
    fn = sync_mod.view if cid is not None else sync_mod.view_all
    if watching:
        try:
            params = inspect.signature(fn).parameters
            if "watching" in params:
                return fn(cid, watching=True) if cid is not None else fn(watching=True)
        except (TypeError, ValueError):
            pass
        for hook_name in ("note_watching", "mark_watching", "touch"):
            hook = getattr(sync_mod, hook_name, None)
            if callable(hook):
                try:
                    hook()
                except Exception:
                    pass
                break
    return fn(cid) if cid is not None else fn()


def _refresh_card_one_liner(cid: str) -> None:
    """Update cached card.json one_liner from saved 'about' briefing (R29)."""
    try:
        card = store.load_json(cid, "card")
        if not isinstance(card, dict):
            return
        loaded = _mod("codestats.brief").load(cid) or {}
        about = (loaded.get("about") or {}).get("data") or {}
        one_liner = about.get("one_liner")
        if isinstance(one_liner, str):
            card["one_liner"] = one_liner
            store.save_json(cid, "card", card)
    except Exception:
        pass


def _rebuild_palette_safe() -> None:
    try:
        _mod("codestats.search").rebuild_palette()
    except Exception:
        pass


def _run_brief_worker(items: list[tuple[str, str]]) -> None:
    """Run one or more briefings sequentially, refreshing card and palette (R10, R29)."""
    any_ok = False
    try:
        brief_mod = _mod("codestats.brief")
        for cid, kind in items:
            try:
                res = brief_mod.generate(cid, kind)
                if isinstance(res, dict) and res.get("ok"):
                    any_ok = True
                    if kind == "about":
                        _refresh_card_one_liner(cid)
            except Exception:
                pass
            finally:
                with _brief_lock:
                    _brief_inflight.discard((cid, kind))
    finally:
        with _brief_lock:
            for item in items:
                _brief_inflight.discard(item)
        if any_ok:
            _rebuild_palette_safe()


def _not_found_html(message: str = "We could not find that page.") -> str:
    """Render a 404 page inside the normal dashboard shell (C 13, R11)."""
    ui = _mod("codestats.ui")
    body = (
        f'<div class="nf-body">'
        f"<p>{ui.esc(message)}</p>"
        f'<p><a class="btn" href="/">Back to Home</a></p>'
        f"</div>"
    )
    content = ui.card("Page not found", body, height=200)
    css = ".nf-body{display:flex;flex-direction:column;gap:12px;padding-top:8px;color:var(--muted)}"
    return ui.shell("Not found", content, active_id="", extra_css=css)


class Handler(BaseHTTPRequestHandler):
    def _port(self) -> int:
        addr = getattr(self.server, "server_address", ("127.0.0.1", 8765))
        return int(addr[1])

    def _valid_host(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        port = self._port()
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _send_bytes(
        self,
        data: bytes,
        content_type: str,
        status: int = 200,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _send_html(self, body: str, status: int = 200) -> None:
        self._send_bytes(body.encode("utf-8"), "text/html; charset=utf-8", status=status)

    def _send_json(self, obj: object, status: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_bytes(raw, "application/json; charset=utf-8", status=status)

    def _send_redirect(self, location: str) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _read_form(self) -> dict[str, list[str]]:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > _MAX_POST_BYTES:
            length = _MAX_POST_BYTES
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        ctype = (self.headers.get("Content-Type") or "").lower()
        if "application/json" in ctype:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    return {str(k): [str(v)] for k, v in parsed.items() if v is not None}
            except ValueError:
                return {}
        return parse_qs(raw, keep_blank_values=True)

    def _handle_static(self, name: str) -> None:
        if not _STATIC_RE.match(name):
            self._send_bytes(b"Not found", "text/plain; charset=utf-8", status=404)
            return
        file_path = REPO / "static" / name
        if not file_path.is_file():
            self._send_bytes(b"Not found", "text/plain; charset=utf-8", status=404)
            return
        ctype = "text/css; charset=utf-8" if name.endswith(".css") else "application/javascript; charset=utf-8"
        try:
            data = file_path.read_bytes()
        except OSError:
            self._send_bytes(b"Not found", "text/plain; charset=utf-8", status=404)
            return
        self._send_bytes(data, ctype, status=200, extra_headers={"Cache-Control": "no-cache"})

    def _handle_api_get(self, path: str, qs: dict[str, list[str]]) -> None:
        if path == "/api/status":
            cid = _q1(qs, "id")
            if not cid or cid == "all":
                return self._send_json(jobs.status_all())
            if store.root_for(cid) is None:
                return self._send_json({"error": "unknown id"}, status=404)
            return self._send_json(jobs.status(cid))

        if path == "/api/live":
            return self._send_json(_mod("codestats.live").snapshot())

        if path == "/api/map":
            cid = _q1(qs, "id")
            if not cid or store.root_for(cid) is None:
                return self._send_json({"error": "unknown id"}, status=404)
            data = _mod("codestats.mapdata").build(cid)
            if not isinstance(data, dict) or "files" not in data:
                data = {"files": [], "people": [], "scanned_ts": None}
            else:
                data.setdefault("files", [])
                data.setdefault("people", [])
                data.setdefault("scanned_ts", None)
            return self._send_json(data)

        if path == "/api/timelapse":
            cid = _q1(qs, "id")
            if not cid or store.root_for(cid) is None:
                return self._send_json({"error": "unknown id"}, status=404)
            data = store.load_analysis(cid, "timelapse")
            if not isinstance(data, dict) or "frames" not in data:
                data = {"frames": []}
            return self._send_json(data)

        if path == "/api/graph":
            cid = _q1(qs, "id")
            if not cid or store.root_for(cid) is None:
                return self._send_json({"error": "unknown id"}, status=404)
            data = store.load_analysis(cid, "imports")
            if not isinstance(data, dict) or "nodes" not in data:
                data = {"nodes": [], "edges": [], "cycles": [], "external": [], "unresolved": 0}
            else:
                data.setdefault("nodes", [])
                data.setdefault("edges", [])
                data.setdefault("cycles", [])
                data.setdefault("external", [])
                data.setdefault("unresolved", 0)
            return self._send_json(data)

        if path == "/api/search":
            q = _q1(qs, "q")
            scope = _q1(qs, "scope") or "all"
            if scope != "all" and store.root_for(scope) is None:
                return self._send_json({"error": "unknown id"}, status=404)
            return self._send_json(_mod("codestats.search").search(q, scope=scope))

        if path == "/api/palette":
            data = store.load_global("palette")
            if not isinstance(data, dict) or "items" not in data:
                data = {"items": []}
            return self._send_json(data)

        if path == "/api/brief":
            cid = _q1(qs, "id")
            if not cid or store.root_for(cid) is None:
                return self._send_json({"error": "unknown id"}, status=404)
            data = _mod("codestats.brief").load(cid)
            if not isinstance(data, dict):
                data = {"about": None, "week": None}
            return self._send_json(data)

        if path == "/api/lobby":
            cid = _q1(qs, "id")
            if not cid or store.root_for(cid) is None:
                return self._send_json({"error": "unknown id"}, status=404)
            return self._send_json(_call_lobby_view(cid, watching=True))

        if path == "/api/lobbies":
            return self._send_json(_call_lobby_view(None, watching=True))

        self._send_json({"error": "not found"}, status=404)

    def _handle_codebase_get(self, path: str, qs: dict[str, list[str]]) -> None:
        rest = path[3:]
        if rest.endswith("/") and len(rest) > 1:
            rest = rest[:-1]
        segs = rest.split("/")
        if not segs or not segs[0] or len(segs) > 2:
            return self._send_html(_not_found_html(), status=404)

        cid = unquote(segs[0])
        root = store.root_for(cid)
        if root is None:
            return self._send_html(_not_found_html("Codebase not found."), status=404)

        if len(segs) == 1:
            _maybe_auto_rescan(cid, root)
            return self._send_html(_page("overview").render(cid))

        sub = segs[1]
        if sub in _SIMPLE_CODEBASE_PAGES:
            _maybe_auto_rescan(cid, root)
            return self._send_html(_page(sub).render(cid))

        if sub == "folders":
            _maybe_auto_rescan(cid, root)
            return self._send_html(_page("folders").render(cid, _q1(qs, "dir")))

        if sub == "trends":
            _maybe_auto_rescan(cid, root)
            rng = _q1(qs, "range") or "90"
            if rng not in _VALID_RANGES:
                rng = "90"
            return self._send_html(_page("trends").render(cid, rng))

        if sub == "compare":
            _maybe_auto_rescan(cid, root)
            return self._send_html(_page("compare").render(cid, _q1(qs, "a"), _q1(qs, "b")))

        if sub == "file":
            _maybe_auto_rescan(cid, root)
            html = _page("file").render(cid, _q1(qs, "path"))
            if html is None:
                return self._send_html(_not_found_html("File not found in the last scan."), status=404)
            return self._send_html(html)

        self._send_html(_not_found_html(), status=404)

    def do_GET(self) -> None:
        start_lobby()
        if not self._valid_host():
            url = urlparse(self.path)
            if url.path.startswith("/api/"):
                return self._send_json({"error": "forbidden"}, status=403)
            return self._send_bytes(b"Forbidden", "text/plain; charset=utf-8", status=403)

        url = urlparse(self.path)
        path = url.path
        qs = parse_qs(url.query, keep_blank_values=True)

        if path.startswith("/static/"):
            return self._handle_static(path[len("/static/"):])

        if path.startswith("/api/"):
            return self._handle_api_get(path, qs)

        if path == "/":
            return self._send_html(_page("home").render())

        if path == "/scan":
            raw = _q1(qs, "path").strip().strip('"')
            is_dir = False
            resolved = ""
            if raw:
                try:
                    p = Path(raw).expanduser()
                    if p.is_dir():
                        is_dir = True
                        resolved = str(p.resolve())
                except OSError:
                    is_dir = False
            if not is_dir:
                msg = f"Not a folder: {raw}" if raw else "Enter a folder path."
                return self._send_html(_page("home").render(error=msg), status=200)
            store.remember(resolved)
            cid = store.codebase_id(resolved)
            _maybe_auto_rescan(cid, resolved)
            return self._send_redirect(f"/c/{cid}")

        if path.startswith("/day/"):
            day_str = unquote(path[len("/day/"):])
            if "/" in day_str:
                return self._send_html(_not_found_html("Invalid date."), status=404)
            html = _page("day").render(day_str)
            if html is None:
                return self._send_html(_not_found_html("Invalid date."), status=404)
            return self._send_html(html)

        if path == "/search":
            q = _q1(qs, "q")
            scope = _q1(qs, "scope") or "all"
            return self._send_html(_page("search").render(q, scope))

        if path.startswith("/") and path[1:] in _GLOBAL_PAGES:
            return self._send_html(_page(path[1:]).render())

        if path.startswith("/c/"):
            return self._handle_codebase_get(path, qs)

        self._send_html(_not_found_html(), status=404)

    def _handle_brief_post(self, form: dict[str, list[str]]) -> None:
        cfg = settings.load() or {}
        if cfg.get("briefs") == "off":
            return self._send_json({"ok": False, "error": "Briefings are turned off in Settings."})

        cid = _q1(form, "id")
        kind = _q1(form, "kind") or "about"

        if cid == "missing":
            brief_mod = _mod("codestats.brief")
            targets: list[tuple[str, str]] = []
            with _brief_lock:
                for card in store.load_cards():
                    if len(targets) >= 5:
                        break
                    c_id = card.get("cid")
                    if not c_id or card.get("missing") or card.get("scanned_ts") is None:
                        continue
                    if (c_id, "about") in _brief_inflight:
                        continue
                    loaded = brief_mod.load(c_id) or {}
                    if loaded.get("about"):
                        continue
                    _brief_inflight.add((c_id, "about"))
                    targets.append((c_id, "about"))
            if not targets:
                return self._send_json({"ok": True, "queued": 0})
            t = threading.Thread(target=_run_brief_worker, args=(targets,), daemon=True)
            t.start()
            return self._send_json({"ok": True, "queued": len(targets)})

        if not cid or store.root_for(cid) is None:
            return self._send_json({"ok": False, "error": "unknown id"}, status=404)

        if kind not in ("about", "week"):
            return self._send_json({"ok": False, "error": "Unknown briefing kind."})

        with _brief_lock:
            if (cid, kind) in _brief_inflight:
                return self._send_json({"ok": True, "already_running": True})
            _brief_inflight.add((cid, kind))

        t = threading.Thread(target=_run_brief_worker, args=([(cid, kind)],), daemon=True)
        t.start()
        return self._send_json({"ok": True, "id": cid, "kind": kind})

    def do_POST(self) -> None:
        start_lobby()
        if not self._valid_host():
            return self._send_json({"ok": False, "error": "forbidden"}, status=403)
        if self.headers.get("X-Codestats") != "1":
            return self._send_json({"ok": False, "error": "forbidden"}, status=403)

        path = urlparse(self.path).path
        form = self._read_form()

        if path == "/api/rescan":
            cid = _q1(form, "id")
            if cid == "all":
                queued = 0
                for raw in store.load_recent():
                    try:
                        if Path(raw).is_dir():
                            jobs.enqueue(raw)
                            queued += 1
                    except OSError:
                        pass
                return self._send_json({"ok": True, "queued": queued})
            root = store.root_for(cid) if cid else None
            if root is None:
                return self._send_json({"ok": False, "error": "unknown id"}, status=404)
            try:
                if not Path(root).is_dir():
                    return self._send_json({"ok": False, "error": "Folder missing."})
            except OSError:
                return self._send_json({"ok": False, "error": "Folder missing."})
            jobs.enqueue(root)
            return self._send_json({"ok": True, "id": cid})

        if path == "/api/forget":
            cid = _q1(form, "id")
            if not cid or store.root_for(cid) is None:
                return self._send_json({"ok": False, "error": "unknown id"}, status=404)
            try:
                _mod("codestats.lobby.sync").leave(cid)
            except Exception:
                pass
            ok = store.forget(cid)
            return self._send_json({"ok": bool(ok)})

        if path == "/api/open":
            cid = _q1(form, "id")
            if not cid or store.root_for(cid) is None:
                return self._send_json({"ok": False, "error": "unknown id"}, status=404)
            kind = _q1(form, "kind")
            rel = _q1(form, "path")
            return self._send_json(_mod("codestats.opener").open_target(cid, kind, rel))

        if path == "/api/brief":
            return self._handle_brief_post(form)

        if path == "/api/settings":
            changes = {k: vals[0] for k, vals in form.items() if vals}
            res = settings.save(changes)
            if not isinstance(res, dict):
                res = {"ok": True, "error": None}
            return self._send_json(res)

        if path == "/api/gh-check":
            return self._send_json(_mod("codestats.lobby.sync").check_me())

        if path == "/api/lobby/join":
            cid = _q1(form, "id")
            if not cid or store.root_for(cid) is None:
                return self._send_json({"ok": False, "error": "unknown id"}, status=404)
            return self._send_json(_mod("codestats.lobby.sync").join(cid))

        if path == "/api/lobby/leave":
            cid = _q1(form, "id")
            if not cid or store.root_for(cid) is None:
                return self._send_json({"ok": False, "error": "unknown id"}, status=404)
            remove = _q1(form, "remove") in ("1", "true", "yes")
            return self._send_json(_mod("codestats.lobby.sync").leave(cid, remove_status=remove))

        if path == "/api/lobby/post":
            cid = _q1(form, "id")
            if not cid or store.root_for(cid) is None:
                return self._send_json({"ok": False, "error": "unknown id"}, status=404)
            text = _q1(form, "text")
            return self._send_json(_mod("codestats.lobby.sync").post(cid, text))

        if path == "/api/lobby/read":
            cid = _q1(form, "id")
            if not cid or store.root_for(cid) is None:
                return self._send_json({"ok": False, "error": "unknown id"}, status=404)
            _mod("codestats.lobby.sync").mark_read(cid)
            return self._send_json({"ok": True})

        self._send_json({"ok": False, "error": "not found"}, status=404)

    def log_message(self, *args) -> None:
        pass
