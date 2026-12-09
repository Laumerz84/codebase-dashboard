"""Every-page-loads end-to-end check.

    python e2e\\check_pages.py                  full check on port 8791
    python e2e\\check_pages.py --port 8844      override server port (>= 8791)
    python e2e\\check_pages.py --fixtures-only  fixture-only smoke mode

Rules implemented:
- Starts dashboard.py on port 8791 (default) with an isolated temp CODESTATS_DATA,
  CODESTATS_DRY_OPEN=1, an empty CODESTATS_CLAUDE_PROJECTS dir, and fake gh / agy CLIs.
- Sets briefings to "off" via POST /api/settings before scanning.
- Discovers local benchmark folders from CODESTATS_BENCH_* env vars or gitignored
  recent.json (falling back cleanly to repo/fixtures on clean clones), times wall-clock
  queued->idle (scan 1) on the primary large git repo, then immediately triggers
  POST /api/rescan and times queued->idle (scan 2), before registering fx-git, a small
  git repo, and a non-git folder. Prints both times and fails if scan 2 is slower than scan 1.
- Waits for all scans through /api/status (up to 30 minutes).
- Requests every GET route of CONTRACTS 13 across all four folders: every tab,
  a sub-folder, a file page, every trends range, every /api/... GET, /scan, every
  static file, unknown cid (HTML + API), non-folder /scan path, invalid /day,
  missing /file, invalid /static, and C 13 403 security guards (W44-13).
- Verifies expected status codes, no "Traceback (most recent call last)" (R56),
  no external host resource loads (script src, resource link href, img/media src,
  CSS url()/@import, static JS fetch/request targets; plain <a href="https://github.com/...">
  and literal link-prefix checks are allowed per R56), < 0.5 s latency for every
  saved-data route (exempting /search with a query, /api/search, /api/live,
  /api/lobby, /api/lobbies per R56), required JSON keys for every /api GET, and
  zero recorded calls in fake_gh and fake_agy.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urlparse

E2E_DIR = Path(__file__).resolve().parent
REPO = E2E_DIR.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(E2E_DIR) not in sys.path:
    sys.path.insert(0, str(E2E_DIR))

import common  # noqa: E402
import make_fixture  # noqa: E402

DEFAULT_PORT = 8791
SCAN_TIMEOUT = 1800.0  # 30 minutes (PLAN 7.2)
MAX_SAVED_SECONDS = 0.5
TRACEBACK_MARKER = "Traceback (most recent call last)"
UNKNOWN_CID = "000000000000"

def _discover_bench_targets(fx_ahead: Path, fx_plain: Path) -> tuple[Path, Path, Path]:
    """Resolve (large_git, small_git, non_git) without hardcoding personal folder paths."""
    env_large = os.environ.get("CODESTATS_BENCH_LARGE", "").strip()
    env_small = os.environ.get("CODESTATS_BENCH_SMALL", "").strip()
    env_plain = os.environ.get("CODESTATS_BENCH_PLAIN", "").strip()

    git_candidates: list[tuple[int, int, Path]] = []
    plain_candidates: list[tuple[int, int, Path]] = []
    recent_file = REPO / "recent.json"
    if recent_file.is_file():
        try:
            import hashlib

            items = json.loads(recent_file.read_text(encoding="utf-8"))
            if isinstance(items, list):
                for raw in items:
                    if not isinstance(raw, str) or not raw.strip():
                        continue
                    p = Path(raw).expanduser()
                    if not p.is_dir() or p.resolve() == REPO.resolve():
                        continue
                    cid = hashlib.sha1(raw.lower().encode()).hexdigest()[:12]
                    card_p = REPO / "cache" / cid / "card.json"
                    loc = 0
                    if card_p.is_file():
                        try:
                            loc = int(json.loads(card_p.read_text(encoding="utf-8")).get("loc") or 0)
                        except Exception:
                            loc = 0
                    fast_drive = 0 if str(p).upper().startswith("F:") else 1
                    is_git = (p / ".git").exists()
                    if is_git:
                        git_candidates.append((fast_drive, loc, p))
                    else:
                        plain_candidates.append((fast_drive, -loc, p))
        except Exception:
            pass

    if env_large:
        large_p = Path(env_large)
    elif git_candidates:
        # Prefer fast drive and large real git codebase (~200k-350k LOC if present, else largest <= 400k).
        bounded = [item for item in git_candidates if item[1] <= 400_000] or git_candidates
        bounded.sort(key=lambda item: (item[0], item[1]), reverse=True)
        large_p = bounded[0][2]
    else:
        large_p = REPO

    if env_small:
        small_p = Path(env_small)
    elif git_candidates:
        smalls = [item for item in git_candidates if item[2] != large_p and 500 <= item[1] <= 15_000]
        if smalls:
            smalls.sort(key=lambda item: (-item[0], item[1]))
            small_p = smalls[0][2]
        else:
            small_p = REPO if large_p != REPO else fx_ahead
    else:
        small_p = fx_ahead

    if env_plain:
        plain_p = Path(env_plain)
    elif plain_candidates:
        plain_candidates.sort(reverse=True)
        plain_p = plain_candidates[0][2]
    else:
        plain_p = fx_plain

    return large_p, small_p, plain_p

STATIC_FILES = [
    "app.css",
    "app.js",
    "live.js",
    "treemap.js",
    "map.js",
    "timelapse.js",
    "graph.js",
    "palette.js",
    "lobby.js",
]

CODEBASE_TABS = [
    "",
    "/map",
    "/timelapse",
    "/activity",
    "/risks",
    "/graph",
    "/stats",
    "/loose",
    "/lobby",
]

TREND_RANGES = ["30", "90", "365", "all"]

# Required JSON keys per CONTRACTS 6-13, LOBBY 6, R40, R41
KEYS_STATUS_ALL = {"jobs", "active", "current", "queued"}
KEYS_JOB_STATUS = {"state", "step", "since", "error", "scanned_ts"}
KEYS_LIVE = {"at", "codebases"}
KEYS_LIVE_ENTRY = {"active", "last_change_ts", "changed_files", "sessions_active", "name"}
KEYS_MAP = {"files", "people", "scanned_ts"}
KEYS_TIMELAPSE = {"frames"}
KEYS_TIMELAPSE_FRAME = {"ts", "h", "n", "total", "set", "del"}
KEYS_GRAPH = {"nodes", "edges", "cycles", "external", "unresolved"}
KEYS_SEARCH = {"q", "seconds", "groups"}
KEYS_SEARCH_GROUP = {"cid", "name", "hits", "more"}
KEYS_PALETTE = {"items"}
KEYS_BRIEF = {"about", "week"}
KEYS_LOBBY_VIEW = {
    "cid",
    "name",
    "can_join",
    "why_not",
    "joined",
    "repo",
    "issue_url",
    "me",
    "members",
    "messages",
    "prs",
    "unread",
    "fetched_ts",
    "error",
}
KEYS_LOBBIES = {"lobbies"}

_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_RESOURCE_LINK_RELS = {
    "stylesheet",
    "preconnect",
    "dns-prefetch",
    "preload",
    "prefetch",
    "icon",
    "shortcut",
    "modulepreload",
    "manifest",
    "apple-touch-icon",
    "import",
}
_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
_CSS_URL_RE = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^)\s'"]+))\s*\)""", re.I)
_CSS_IMPORT_RE = re.compile(r"""@import\s+(?:url\(\s*)?(?:"([^"]*)"|'([^']*)')""", re.I)
_META_REFRESH_URL_RE = re.compile(r"""url\s*=\s*['"]?([^'";\s]+)""", re.I)

_JS_NETWORK_RES = [
    re.compile(r"""\bfetch\s*\(\s*["'`]([^"'`]+)["'`]"""),
    re.compile(r"""\.open\s*\(\s*["'`][A-Z]+["'`]\s*,\s*["'`]([^"'`]+)["'`]""", re.I),
    re.compile(r"""\bnew\s+(?:EventSource|WebSocket)\s*\(\s*["'`]([^"'`]+)["'`]"""),
    re.compile(r"""\bsendBeacon\s*\(\s*["'`]([^"'`]+)["'`]"""),
    re.compile(r"""\bimport\s*\(\s*["'`]([^"'`]+)["'`]"""),
    re.compile(r"""\bcs\.(?:get|post)\s*\(\s*["'`]([^"'`]+)["'`]"""),
    re.compile(r"""\.src\s*=\s*["'`]([^"'`]+)["'`]"""),
]


def _is_external_url(raw: str) -> bool:
    u = raw.strip().strip("'\"")
    if not u:
        return False
    low = u.lower()
    if low.startswith(("data:", "blob:", "about:", "javascript:", "mailto:", "#")):
        return False
    if u.startswith("//"):
        host = (urlparse("http:" + u).hostname or "").lower()
        return bool(host) and host not in _LOCAL_HOSTS
    if low.startswith(("http://", "https://", "ws://", "wss://")):
        host = (urlparse(u).hostname or "").lower()
        return bool(host) and host not in _LOCAL_HOSTS
    return False


def _find_external_css_refs(css_text: str) -> list[str]:
    clean = _CSS_COMMENT_RE.sub("", css_text)
    found: list[str] = []
    for m in _CSS_URL_RE.finditer(clean):
        url = m.group(1) or m.group(2) or m.group(3) or ""
        if _is_external_url(url):
            found.append(f"css url({url})")
    for m in _CSS_IMPORT_RE.finditer(clean):
        url = m.group(1) or m.group(2) or ""
        if _is_external_url(url):
            found.append(f"css @import {url}")
    return found


def _find_external_js_refs(js_text: str) -> list[str]:
    found: list[str] = []
    for rx in _JS_NETWORK_RES:
        for m in rx.finditer(js_text):
            url = m.group(1)
            if _is_external_url(url):
                found.append(f"js request {url}")
    return found


class _ExternalHTMLFinder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.refs: list[str] = []
        self._in_tag: str | None = None
        self._buf: list[str] = []

    def _check_attr(self, tag: str, attr: str, val: str | None) -> None:
        if val and _is_external_url(val):
            self.refs.append(f"<{tag} {attr}={val!r}>")

    def _check_srcset(self, tag: str, val: str | None) -> None:
        if not val:
            return
        for part in val.split(","):
            tokens = part.strip().split()
            if tokens and _is_external_url(tokens[0]):
                self.refs.append(f"<{tag} srcset={tokens[0]!r}>")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        amap = {k.lower(): (v or "") for k, v in attrs}

        if t == "script":
            self._check_attr(t, "src", amap.get("src"))
            self._in_tag = "script"
            self._buf = []
        elif t == "style":
            self._in_tag = "style"
            self._buf = []
        elif t == "link":
            rel_tokens = {r.lower() for r in amap.get("rel", "").split() if r}
            if not rel_tokens or (rel_tokens & _RESOURCE_LINK_RELS):
                self._check_attr(t, "href", amap.get("href"))
        elif t in ("img", "source"):
            self._check_attr(t, "src", amap.get("src"))
            self._check_srcset(t, amap.get("srcset"))
        elif t in ("iframe", "audio", "embed"):
            self._check_attr(t, "src", amap.get("src"))
        elif t == "video":
            self._check_attr(t, "src", amap.get("src"))
            self._check_attr(t, "poster", amap.get("poster"))
        elif t == "object":
            self._check_attr(t, "data", amap.get("data"))
        elif t == "meta" and amap.get("http-equiv", "").lower() == "refresh":
            m = _META_REFRESH_URL_RE.search(amap.get("content", ""))
            if m and _is_external_url(m.group(1)):
                self.refs.append(f"<meta refresh {m.group(1)!r}>")

        if "style" in amap and amap["style"]:
            self.refs.extend(_find_external_css_refs(amap["style"]))

    def handle_data(self, data: str) -> None:
        if self._in_tag in ("script", "style"):
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == self._in_tag:
            text = "".join(self._buf)
            if t == "style":
                self.refs.extend(_find_external_css_refs(text))
            elif t == "script":
                self.refs.extend(_find_external_js_refs(text))
            self._in_tag = None
            self._buf = []


def _find_external_html_refs(html_text: str) -> list[str]:
    parser = _ExternalHTMLFinder()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception:
        pass
    return parser.refs


def _timed_get(
    port: int,
    path: str,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> tuple[int, dict[str, str], str, float]:
    t0 = time.perf_counter()
    status, hdrs, body = common.get(port, path, headers=headers, timeout=timeout)
    return status, hdrs, body, time.perf_counter() - t0


def _check_html(
    port: int,
    label: str,
    path: str,
    *,
    expect_status: int = 200,
    check_speed: bool = True,
) -> str:
    try:
        status, _, body, elapsed = _timed_get(port, path)
    except Exception as ex:
        common.check(label, False, f"request error: {ex}")
        return ""
    has_tb = TRACEBACK_MARKER in body
    ext = _find_external_html_refs(body)
    slow = check_speed and elapsed >= MAX_SAVED_SECONDS

    problems: list[str] = []
    if status != expect_status:
        problems.append(f"status {status} != {expect_status}")
    if has_tb:
        problems.append("contains Traceback")
    if ext:
        problems.append(f"external refs: {ext[:3]}")
    if slow:
        problems.append(f"slow {elapsed:.3f}s >= {MAX_SAVED_SECONDS}s")

    detail = f"status={status} {elapsed * 1000:.0f}ms"
    if problems:
        detail += " | " + "; ".join(problems)
    common.check(label, not problems, detail)
    return body


def _check_json(
    port: int,
    label: str,
    path: str,
    required_keys: set[str],
    *,
    expect_status: int = 200,
    check_speed: bool = True,
) -> dict | None:
    try:
        status, _, body, elapsed = _timed_get(port, path)
    except Exception as ex:
        common.check(label, False, f"request error: {ex}")
        return None

    has_tb = TRACEBACK_MARKER in body
    slow = check_speed and elapsed >= MAX_SAVED_SECONDS
    parsed = None
    parse_err = ""
    try:
        parsed = json.loads(body)
    except ValueError as ex:
        parse_err = str(ex)

    problems: list[str] = []
    if status != expect_status:
        problems.append(f"status {status} != {expect_status}")
    if has_tb:
        problems.append("contains Traceback")
    if parse_err:
        problems.append(f"invalid JSON: {parse_err}")
    elif not isinstance(parsed, dict):
        problems.append(f"JSON root is {type(parsed).__name__}, expected object")
    else:
        missing = sorted(required_keys - set(parsed.keys()))
        if missing:
            problems.append(f"missing keys {missing}")
    if slow:
        problems.append(f"slow {elapsed:.3f}s >= {MAX_SAVED_SECONDS}s")

    detail = f"status={status} {elapsed * 1000:.0f}ms"
    if problems:
        detail += " | " + "; ".join(problems)
    common.check(label, not problems, detail)
    return parsed if isinstance(parsed, dict) else None


def _count_jsonl(path: Path) -> int:
    if not path.is_file():
        return 0
    try:
        return sum(1 for ln in path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip())
    except OSError:
        return 0


def _pick_sample_file_and_dir(map_data: dict | None, preferred_file: str = "") -> tuple[str, str]:
    files = (map_data or {}).get("files") if isinstance(map_data, dict) else None
    if not isinstance(files, list) or not files:
        return "", ""
    paths = [row[0] for row in files if isinstance(row, list) and row and isinstance(row[0], str)]
    if not paths:
        return "", ""
    sample_file = preferred_file if preferred_file in paths else paths[0]
    sample_dir = ""
    for p in paths:
        if "/" in p:
            sample_dir = p.rsplit("/", 1)[0]
            break
    return sample_file, sample_dir


def _run_checks(port: int, fixtures_only: bool) -> int:
    tmp = Path(tempfile.mkdtemp(prefix="codestats-pages-"))
    try:
        data_dir = tmp / "data"
        fx_dir = tmp / "fx"
        gh_dir = tmp / "fake_gh"
        agy_dir = tmp / "fake_agy"
        claude_dir = tmp / "empty_claude"
        claude_dir.mkdir(parents=True, exist_ok=True)

        make_fixture.build(fx_dir)
        fx_git = (fx_dir / "fx-git").resolve()
        fx_ahead = (fx_dir / "fx-ahead").resolve()
        fx_plain = (fx_dir / "fx-plain").resolve()

        if fixtures_only:
            timed_name, timed_path = "fx-git", fx_git
            other_folders = [("fx-plain", fx_plain)]
        else:
            large_p, small_p, plain_p = _discover_bench_targets(fx_ahead, fx_plain)
            timed_name, timed_path = large_p.name or "large-repo", large_p
            other_folders = [
                ("fx-git", fx_git),
                (small_p.name or "small-repo", small_p),
                (plain_p.name or "plain-dir", plain_p),
            ]

        all_exist = True
        for name, p in [(timed_name, timed_path), *other_folders]:
            ok = p.is_dir()
            if not ok:
                all_exist = False
                common.check(f"target folder exists: {name}", False, str(p))
        if not all_exist:
            return common.finish()

        env = common.fake_env(gh_dir, "alice", agy_dir)
        env["CODESTATS_CLAUDE_PROJECTS"] = str(claude_dir)

        with common.Server(port, data_dir, env=env):
            # Set briefings to off before scanning (PLAN 7.2)
            st, body = common.post(port, "/api/settings", {"briefs": "off"})
            try:
                s_obj = json.loads(body)
            except ValueError:
                s_obj = {}
            common.check(
                "POST /api/settings briefs=off",
                st == 200 and isinstance(s_obj, dict) and s_obj.get("ok") is True,
                f"status={st} body={body[:120]!r}",
            )

            # 1. Timed repo first: scan 1 then immediate scan 2
            t0 = time.perf_counter()
            timed_cid = common.register(port, timed_path)
            common.wait_idle(port, timeout=SCAN_TIMEOUT, raise_on_error=True)
            t_first = time.perf_counter() - t0

            t0 = time.perf_counter()
            st, body = common.post(port, "/api/rescan", {"id": timed_cid})
            try:
                r_obj = json.loads(body)
            except ValueError:
                r_obj = {}
            common.check(
                f"POST /api/rescan ({timed_name})",
                st == 200 and isinstance(r_obj, dict) and r_obj.get("ok") is True,
                f"status={st} body={body[:120]!r}",
            )
            common.wait_idle(port, timeout=SCAN_TIMEOUT, raise_on_error=True)
            t_second = time.perf_counter() - t0

            print(
                f"INFO  {timed_path} full scan times: first={t_first:.2f}s  second={t_second:.2f}s",
                flush=True,
            )
            common.check(
                f"{timed_name} second full scan not slower than first",
                t_second <= t_first,
                f"first={t_first:.2f}s second={t_second:.2f}s",
            )

            # 2. Register remaining folders and wait until idle
            folders: list[tuple[str, Path, str]] = [(timed_name, timed_path, timed_cid)]
            for name, p in other_folders:
                cid = common.register(port, p)
                folders.append((name, p, cid))
            common.wait_idle(port, timeout=SCAN_TIMEOUT, raise_on_error=True)

            # 3. Verify /api/status shows all registered folders idle (no error state)
            status_all = _check_json(port, "GET /api/status", "/api/status", KEYS_STATUS_ALL)
            if status_all:
                jobs_map = status_all.get("jobs")
                for name, _, cid in folders:
                    j = jobs_map.get(cid) if isinstance(jobs_map, dict) else None
                    ok = (
                        isinstance(j, dict)
                        and KEYS_JOB_STATUS.issubset(j.keys())
                        and j.get("state") == "idle"
                    )
                    common.check(
                        f"scan completed idle ({name})",
                        ok,
                        f"job={j!r}",
                    )

            # 4. Global HTML pages
            yesterday = (date.today() - timedelta(days=1)).isoformat()
            _check_html(port, "GET /", "/")
            _check_html(port, f"GET /day/{yesterday}", f"/day/{yesterday}")
            _check_html(port, "GET /day/2000-01-01 (empty day)", "/day/2000-01-01")
            _check_html(port, "GET /day/not-a-date (404)", "/day/not-a-date", expect_status=404)
            _check_html(port, "GET /search (empty)", "/search")
            _check_html(port, "GET /search?q=TODO&scope=all", "/search?q=TODO&scope=all", check_speed=False)
            _check_html(port, "GET /parts", "/parts")
            _check_html(port, "GET /shared", "/shared")
            _check_html(port, "GET /lobbies", "/lobbies")
            _check_html(port, "GET /settings", "/settings")

            # 5. Global API GETs
            live_data = _check_json(port, "GET /api/live", "/api/live", KEYS_LIVE, check_speed=False)
            if live_data and isinstance(live_data.get("codebases"), dict):
                bad_entries = [
                    cid
                    for cid, entry in live_data["codebases"].items()
                    if not isinstance(entry, dict) or not KEYS_LIVE_ENTRY.issubset(entry.keys())
                ]
                common.check(
                    "GET /api/live entry keys",
                    not bad_entries,
                    f"bad={bad_entries}" if bad_entries else f"{len(live_data['codebases'])} codebases",
                )

            search_data = _check_json(
                port,
                "GET /api/search?q=TODO&scope=all",
                "/api/search?q=TODO&scope=all",
                KEYS_SEARCH,
                check_speed=False,
            )
            if search_data and isinstance(search_data.get("groups"), list) and search_data["groups"]:
                bad_groups = [
                    i
                    for i, g in enumerate(search_data["groups"])
                    if not isinstance(g, dict) or not KEYS_SEARCH_GROUP.issubset(g.keys())
                ]
                common.check("GET /api/search group keys", not bad_groups, f"{len(search_data['groups'])} groups")

            palette_data = _check_json(port, "GET /api/palette", "/api/palette", KEYS_PALETTE)
            if palette_data is not None:
                common.check(
                    "GET /api/palette items is list",
                    isinstance(palette_data.get("items"), list),
                    f"{len(palette_data.get('items') or [])} items",
                )

            lobbies_data = _check_json(port, "GET /api/lobbies", "/api/lobbies", KEYS_LOBBIES, check_speed=False)
            if lobbies_data is not None:
                common.check(
                    "GET /api/lobbies list empty (none joined)",
                    lobbies_data.get("lobbies") == [],
                    f"lobbies={lobbies_data.get('lobbies')!r}",
                )

            # 6. Per-folder routes and APIs
            for name, folder_path, cid in folders:
                # Per-folder API GETs first so we discover a real file and subfolder
                _check_json(port, f"GET /api/status?id= ({name})", f"/api/status?id={cid}", KEYS_JOB_STATUS)

                map_data = _check_json(port, f"GET /api/map?id= ({name})", f"/api/map?id={cid}", KEYS_MAP)
                if map_data and isinstance(map_data.get("files"), list) and map_data["files"]:
                    row0 = map_data["files"][0]
                    common.check(
                        f"GET /api/map row shape ({name})",
                        isinstance(row0, list) and len(row0) == 11,
                        f"len={len(row0) if isinstance(row0, list) else type(row0).__name__}",
                    )

                tl_data = _check_json(
                    port, f"GET /api/timelapse?id= ({name})", f"/api/timelapse?id={cid}", KEYS_TIMELAPSE
                )
                if tl_data and isinstance(tl_data.get("frames"), list) and tl_data["frames"]:
                    f0 = tl_data["frames"][0]
                    common.check(
                        f"GET /api/timelapse frame keys ({name})",
                        isinstance(f0, dict) and KEYS_TIMELAPSE_FRAME.issubset(f0.keys()),
                        f"{len(tl_data['frames'])} frames",
                    )

                _check_json(port, f"GET /api/graph?id= ({name})", f"/api/graph?id={cid}", KEYS_GRAPH)
                _check_json(
                    port,
                    f"GET /api/search scoped ({name})",
                    f"/api/search?q=TODO&scope={cid}",
                    KEYS_SEARCH,
                    check_speed=False,
                )
                _check_json(port, f"GET /api/brief?id= ({name})", f"/api/brief?id={cid}", KEYS_BRIEF)
                _check_json(
                    port,
                    f"GET /api/lobby?id= ({name})",
                    f"/api/lobby?id={cid}",
                    KEYS_LOBBY_VIEW,
                    check_speed=False,
                )

                # Every codebase tab (Overview + 8 simple tabs)
                for tab in CODEBASE_TABS:
                    _check_html(port, f"GET /c/<cid>{tab or ' (overview)'} ({name})", f"/c/{cid}{tab}")

                # Folders: root and a sub-folder
                preferred_file = "src/app.py" if name == "fx-git" else ""
                sample_file, sample_dir = _pick_sample_file_and_dir(map_data, preferred_file=preferred_file)
                _check_html(port, f"GET /c/<cid>/folders ({name})", f"/c/{cid}/folders")
                sub_dir = sample_dir if sample_dir else "nonexistent_sub"
                _check_html(
                    port,
                    f"GET /c/<cid>/folders?dir={sub_dir} ({name})",
                    f"/c/{cid}/folders?dir={quote(sub_dir, safe='/')}",
                )

                # Trends: default and every range
                _check_html(port, f"GET /c/<cid>/trends ({name})", f"/c/{cid}/trends")
                for rng in TREND_RANGES:
                    _check_html(port, f"GET /c/<cid>/trends?range={rng} ({name})", f"/c/{cid}/trends?range={rng}")

                # Compare
                _check_html(port, f"GET /c/<cid>/compare ({name})", f"/c/{cid}/compare?a=&b=")

                # File page: real file (200) and missing file (404)
                if sample_file:
                    _check_html(
                        port,
                        f"GET /c/<cid>/file?path={sample_file} ({name})",
                        f"/c/{cid}/file?path={quote(sample_file, safe='/')}",
                    )
                _check_html(
                    port,
                    f"GET /c/<cid>/file missing path 404 ({name})",
                    f"/c/{cid}/file?path=__codestats_missing_file__.py",
                    expect_status=404,
                )

                # Scoped search HTML page
                _check_html(
                    port,
                    f"GET /search scoped ({name})",
                    f"/search?q=TODO&scope={cid}",
                    check_speed=False,
                )

                # Old /scan address -> 302 redirect to /c/<cid>
                scan_url = f"/scan?path={quote(str(folder_path), safe='')}"
                st_s, hdrs_s, body_s, el_s = _timed_get(port, scan_url)
                loc = hdrs_s.get("location", "")
                ok_scan = st_s == 302 and loc == f"/c/{cid}" and el_s < MAX_SAVED_SECONDS
                common.check(
                    f"GET /scan?path=... 302 ({name})",
                    ok_scan,
                    f"status={st_s} location={loc!r} {el_s * 1000:.0f}ms",
                )

            # 7. Every static file (200, fast, no external host loads/requests) + invalid static (404)
            for fname in STATIC_FILES:
                st_f, _, text_f, el_f = _timed_get(port, f"/static/{fname}")
                ext_f = _find_external_css_refs(text_f) if fname.endswith(".css") else _find_external_js_refs(text_f)
                problems = []
                if st_f != 200:
                    problems.append(f"status {st_f} != 200")
                if ext_f:
                    problems.append(f"external refs: {ext_f[:3]}")
                if el_f >= MAX_SAVED_SECONDS:
                    problems.append(f"slow {el_f:.3f}s")
                detail = f"status={st_f} {len(text_f)}B {el_f * 1000:.0f}ms"
                if problems:
                    detail += " | " + "; ".join(problems)
                common.check(f"GET /static/{fname}", not problems, detail)

            for bad_static in ("does_not_exist.js", "BAD.js", "..%2Fdashboard.py"):
                st_b, _, _, _ = _timed_get(port, f"/static/{bad_static}")
                common.check(f"GET /static/{bad_static} -> 404", st_b == 404, f"status={st_b}")

            # 8. Unknown id (HTML 404 + API 404 JSON) and non-folder /scan (200 home with error)
            _check_html(port, "GET /c/<unknown> -> 404", f"/c/{UNKNOWN_CID}", expect_status=404)
            _check_html(port, "GET /c/<unknown>/stats -> 404", f"/c/{UNKNOWN_CID}/stats", expect_status=404)
            for api_ep in ("status", "map", "timelapse", "graph", "brief", "lobby"):
                err_obj = _check_json(
                    port,
                    f"GET /api/{api_ep}?id=<unknown> -> 404",
                    f"/api/{api_ep}?id={UNKNOWN_CID}",
                    {"error"},
                    expect_status=404,
                )
                if err_obj is not None:
                    common.check(
                        f"GET /api/{api_ep}?id=<unknown> error text",
                        err_obj.get("error") == "unknown id",
                        f"got {err_obj.get('error')!r}",
                    )

            bad_folder = r"Z:\codestats_not_a_folder_987654321"
            _check_html(
                port,
                "GET /scan?path=<not-a-folder> -> 200 home",
                f"/scan?path={quote(bad_folder, safe='')}",
                expect_status=200,
            )

            # 9. C 13 security guards: bad Host header -> 403; POST without X-Codestats -> 403 (W44-13)
            st_h1, _, _, _ = _timed_get(port, "/", headers={"Host": f"evil.example:{port}"})
            common.check("GET / bad Host -> 403", st_h1 == 403, f"status={st_h1}")
            st_h2, _, _, _ = _timed_get(port, "/api/status", headers={"Host": f"evil.example:{port}"})
            common.check("GET /api/status bad Host -> 403", st_h2 == 403, f"status={st_h2}")
            st_p, _ = common.post(port, "/api/rescan", {"id": timed_cid}, headers={"X-Codestats": None})
            common.check("POST without X-Codestats -> 403", st_p == 403, f"status={st_p}")

            # 10. Zero calls to fake_gh and fake_agy (PLAN 7.2, R2)
            gh_calls = _count_jsonl(gh_dir / "calls.jsonl")
            agy_calls = _count_jsonl(agy_dir / "calls.jsonl")
            common.check("fake_gh recorded zero calls", gh_calls == 0, f"{gh_calls} calls")
            common.check("fake_agy recorded zero calls", agy_calls == 0, f"{agy_calls} calls")

        return common.finish()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Codebase Dashboard every-page-loads check (PLAN 7.2)")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("CODESTATS_CHECK_PORT", DEFAULT_PORT)),
        help=f"Test server port >= 8791 (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--fixtures-only",
        action="store_true",
        help="Smoke mode using fx-git and fx-plain only (skips local benchmark folders)",
    )
    args = parser.parse_args(argv)
    return _run_checks(args.port, fixtures_only=args.fixtures_only)


if __name__ == "__main__":
    sys.exit(main())
