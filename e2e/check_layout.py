"""Nothing-moves layout check (PLAN 7.3, R57, W45-7..W45-9).

Runs headless Brave via the Chrome DevTools Protocol (e2e\\cdp.py) with a
throwaway profile under .tmp\\ against an isolated test server on port 8791
(temp CODESTATS_DATA, fake gh and fake agy, CODESTATS_DRY_OPEN=1).

Checks:
  1. Interactive cases (run first while fx-git's notes.txt is < 300 s old):
     - Home page: "Working now" refreshes twice after initial load (>= 3 /api/live
       fetches and >= 2 live ticks), layout shift == 0, no horizontal overflow.
     - Ctrl+K palette: open via Ctrl+K, type "app", verify rows render, layout
       shift == 0 (counting all entries including hadRecentInput), no overflow.
     - Rescan on fx-git Overview: click [data-rescan], wait for reload, layout
       shift == 0 both before and after reload, no overflow.
  2. Static page matrix:
     - Every page of fx-git and a local git codebase (all 13 codebase routes plus
       one subfolder when present) plus the 7 global pages (/, /day/<yesterday>,
       /search?q=x0, /parts, /shared, /lobbies, /settings).
     - Both viewports (1920x1080 and 375x812) and both themes (light and dark).
     - Wait 3 s after load (so map, time-lapse, and graph canvases finish
       drawing), verify PerformanceObserver layout-shift total == 0, verify
       observer self-test detects a deliberate shift, verify data-theme matches,
       and verify no horizontal scroll at either width.

Usage:
    python e2e\\check_layout.py
    python e2e\\check_layout.py --port 8845 --only fx-git:map
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

E2E_DIR = Path(__file__).resolve().parent
REPO = E2E_DIR.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(E2E_DIR) not in sys.path:
    sys.path.insert(0, str(E2E_DIR))

import cdp
import common
import make_fixture

import os


def _discover_sample_repo() -> Path:
    env_p = os.environ.get("CODESTATS_BENCH_SMALL", "").strip()
    if env_p:
        return Path(env_p)
    recent_file = REPO / "recent.json"
    if recent_file.is_file():
        try:
            import hashlib

            items = json.loads(recent_file.read_text(encoding="utf-8"))
            candidates: list[tuple[int, int, Path]] = []
            if isinstance(items, list):
                for raw in items:
                    if not isinstance(raw, str) or not raw.strip():
                        continue
                    p = Path(raw).expanduser()
                    if not p.is_dir() or not (p / ".git").exists():
                        continue
                    cid = hashlib.sha1(raw.lower().encode()).hexdigest()[:12]
                    card_p = REPO / "cache" / cid / "card.json"
                    loc = 5000
                    if card_p.is_file():
                        try:
                            loc = int(json.loads(card_p.read_text(encoding="utf-8")).get("loc") or 5000)
                        except Exception:
                            loc = 5000
                    if 500 <= loc <= 15_000:
                        fast_drive = 0 if str(p).upper().startswith("F:") else 1
                        candidates.append((-fast_drive, loc, p))
            if candidates:
                candidates.sort()
                return candidates[0][2]
        except Exception:
            pass
    return REPO
VIEWPORTS: list[tuple[int, int]] = [(1920, 1080), (375, 812)]
THEMES: list[bool] = [False, True]  # light batch first, then dark batch
DEFAULT_PORT = 8791
DEFAULT_WAIT = 3.0
DEFAULT_BATCH = 4
PUSH_WAIT = 0.7

# Installed via Page.addScriptToEvaluateOnNewDocument before first paint and on reload.
# Clears codestats-theme from localStorage so Emulation.setEmulatedMedia controls theme.
INIT_OBSERVER_JS = r"""
(() => {
  try { localStorage.removeItem("codestats-theme"); } catch (e) {}
  window.__ls = { total: 0, noInputTotal: 0, n: 0, entries: [] };
  window.__liveFetches = 0;
  window.__docStamp = Date.now() + "-" + Math.random().toString(36).slice(2);
  const origFetch = window.fetch ? window.fetch.bind(window) : null;
  if (origFetch) {
    window.fetch = async function (input, init) {
      const url = typeof input === "string"
        ? input
        : (input && input.url) ? input.url : String(input || "");
      const resp = await origFetch(input, init);
      if (url.indexOf("/api/live") !== -1) {
        window.__liveFetches += 1;
      }
      return resp;
    };
  }
  try {
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) {
        window.__ls.total += e.value;
        if (!e.hadRecentInput) window.__ls.noInputTotal += e.value;
        window.__ls.n += 1;
        if (window.__ls.entries.length < 6) {
          window.__ls.entries.push({
            value: Math.round(e.value * 100000) / 100000,
            at: Math.round(e.startTime),
            input: Boolean(e.hadRecentInput),
            what: (e.sources || []).slice(0, 3).map((s) => {
              if (!s || !s.node) return "?";
              const el = s.node;
              if (el.id) return "#" + el.id;
              if (el.className && typeof el.className === "string" && el.className.trim()) {
                return el.tagName.toLowerCase() + "." + el.className.trim().split(/\s+/).slice(0, 2).join(".");
              }
              return el.nodeName;
            }),
          });
        }
      }
    }).observe({ type: "layout-shift", buffered: true });
    window.__lsInstalled = true;
  } catch (err) {
    window.__lsInstalled = false;
    window.__lsError = String(err);
  }
})();
"""

READ_METRICS_JS = r"""
(() => {
  const de = document.documentElement;
  const body = document.body;
  window.scrollTo(1e7, 0);
  const scrollXAfter = Math.round(window.scrollX || 0);
  window.scrollTo(0, 0);
  const text = body ? (body.innerText || "") : "";
  return {
    installed: Boolean(window.__lsInstalled),
    lsError: window.__lsError || "",
    total: window.__ls ? window.__ls.total : -1,
    noInputTotal: window.__ls ? window.__ls.noInputTotal : -1,
    n: window.__ls ? window.__ls.n : 0,
    entries: window.__ls ? window.__ls.entries : [],
    sw: de ? de.scrollWidth : 0,
    cw: de ? de.clientWidth : 0,
    scrollX: scrollXAfter,
    theme: de ? (de.getAttribute("data-theme") || "") : "",
    textLen: text.trim().length,
    hasTraceback: text.indexOf("Traceback (most recent call last)") !== -1,
  };
})();
"""

PUSH_TRIGGER_JS = r"""
(() => {
  const host = document.querySelector(".main") || document.querySelector("main") || document.body;
  if (!host) return false;
  const d = document.createElement("div");
  d.setAttribute("data-check-push", "1");
  d.style.height = "80px";
  d.style.flex = "none";
  host.prepend(d);
  return true;
})();
"""

READ_SHIFT_TOTAL_JS = "window.__ls ? window.__ls.total : -1"


def _pick_file_and_dir(
    map_data: dict | None,
    preferred_file: str | None = None,
    preferred_dir: str | None = None,
) -> tuple[str | None, str | None]:
    """Choose one code file and one non-root subfolder from /api/map data."""
    files = [
        str(row[0])
        for row in ((map_data or {}).get("files") or [])
        if isinstance(row, (list, tuple)) and row and row[0]
    ]
    file_path = preferred_file if (preferred_file and (preferred_file in files or not files)) else (files[0] if files else None)
    sub_dir = preferred_dir
    if not sub_dir:
        for p in files:
            norm = p.replace("\\", "/")
            if "/" in norm:
                sub_dir = norm.rsplit("/", 1)[0]
                break
    return file_path, sub_dir


def _codebase_routes(
    prefix: str,
    cid: str,
    map_data: dict | None,
    preferred_file: str | None = None,
    preferred_dir: str | None = None,
) -> list[tuple[str, str]]:
    """All 13 codebase routes (plus one subfolder route when a subfolder exists)."""
    cid_q = quote(cid, safe="")
    file_path, sub_dir = _pick_file_and_dir(map_data, preferred_file=preferred_file, preferred_dir=preferred_dir)
    routes: list[tuple[str, str]] = [
        (f"{prefix}:overview", f"/c/{cid_q}"),
        (f"{prefix}:map", f"/c/{cid_q}/map"),
        (f"{prefix}:timelapse", f"/c/{cid_q}/timelapse"),
        (f"{prefix}:folders", f"/c/{cid_q}/folders"),
    ]
    if sub_dir:
        routes.append((f"{prefix}:folders({sub_dir})", f"/c/{cid_q}/folders?dir={quote(sub_dir, safe='')}"))
    routes.extend(
        [
            (f"{prefix}:activity", f"/c/{cid_q}/activity"),
            (f"{prefix}:risks", f"/c/{cid_q}/risks"),
            (f"{prefix}:graph", f"/c/{cid_q}/graph"),
            (f"{prefix}:stats", f"/c/{cid_q}/stats"),
            (f"{prefix}:trends", f"/c/{cid_q}/trends"),
            (f"{prefix}:compare", f"/c/{cid_q}/compare"),
            (f"{prefix}:loose", f"/c/{cid_q}/loose"),
            (f"{prefix}:lobby", f"/c/{cid_q}/lobby"),
        ]
    )
    if file_path:
        routes.append((f"{prefix}:file", f"/c/{cid_q}/file?path={quote(file_path, safe='')}"))
    return routes


def build_routes(
    fx_cid: str,
    fx_map: dict | None,
    cloud_cid: str | None = None,
    cloud_map: dict | None = None,
    yesterday: str | None = None,
    cloud_label: str = "sample-repo",
) -> list[tuple[str, str]]:
    """Build the complete (label, path) list per PLAN 7.3 and W45-7."""
    day_str = yesterday or (date.today() - timedelta(days=1)).strftime("%Y-%m-%d")
    routes: list[tuple[str, str]] = []
    routes.extend(
        _codebase_routes("fx-git", fx_cid, fx_map, preferred_file="src/app.py", preferred_dir="src")
    )
    if cloud_cid:
        routes.extend(_codebase_routes(cloud_label, cloud_cid, cloud_map))
    routes.extend(
        [
            ("global:home", "/"),
            (f"global:day({day_str})", f"/day/{day_str}"),
            ("global:search", "/search?q=x0"),
            ("global:parts", "/parts"),
            ("global:shared", "/shared"),
            ("global:lobbies", "/lobbies"),
            ("global:settings", "/settings"),
        ]
    )
    return routes


def judge_page(
    metrics: dict | None,
    pushed_total: float | None,
    expected_theme: str,
    width: int,
) -> list[str]:
    """Return plain-English failure reasons for one measured page (empty = PASS)."""
    bad: list[str] = []
    if not isinstance(metrics, dict):
        return ["no metrics returned from browser"]
    if not metrics.get("installed"):
        err = metrics.get("lsError") or "unknown error"
        bad.append(f"PerformanceObserver not installed ({err})")
    if metrics.get("hasTraceback"):
        bad.append("page contains Traceback")
    if int(metrics.get("textLen") or 0) < 20:
        bad.append(f"page rendered almost no text ({metrics.get('textLen', 0)} chars)")
    theme = str(metrics.get("theme") or "")
    if theme != expected_theme:
        bad.append(f"data-theme={theme!r}, expected {expected_theme!r}")
    total = float(metrics.get("total", -1))
    if total != 0.0:
        entries = metrics.get("entries") or []
        bad.append(f"layout shift {total:.5f} in {metrics.get('n', 0)} moves, first: {entries[:3]}")
    if pushed_total is None or not (float(pushed_total) > max(0.0, total)):
        bad.append(f"observer self-test failed (before={total}, after push={pushed_total})")
    sw = int(metrics.get("sw") or 0)
    cw = int(metrics.get("cw") or 0)
    sx = int(metrics.get("scrollX") or 0)
    if sw > cw or sx > 0:
        bad.append(f"scrolls sideways at {width}px (scrollWidth {sw} > clientWidth {cw}, scrollX {sx})")
    return bad


def _fetch_map_json(port: int, cid: str) -> dict:
    status, _, text = common.get(port, f"/api/map?id={quote(cid, safe='')}")
    if status == 200:
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
    return {"files": [], "people": [], "scanned_ts": None}


def run_static_batch(
    browser: cdp.Browser,
    base_url: str,
    batch: list[tuple[str, str, int, int, bool]],
    wait_seconds: float = DEFAULT_WAIT,
) -> None:
    """Open up to N tabs together, wait wait_seconds after load, measure, and self-test."""
    opened: list[tuple[str, int, int, bool, cdp.Page | None, str | None]] = []
    try:
        for label, path, width, height, dark in batch:
            url = f"{base_url}{path}"
            try:
                page = browser.open(url, width, height, dark=dark, init_js=INIT_OBSERVER_JS, wait_load=True)
                opened.append((label, width, height, dark, page, None))
            except Exception as exc:
                opened.append((label, width, height, dark, None, f"failed to open ({exc})"))

        if any(p is not None for _, _, _, _, p, _ in opened):
            time.sleep(max(0.0, float(wait_seconds)))

        # Read metrics from every opened page, then trigger deliberate push in parallel.
        measurements: list[tuple[dict | None, str | None]] = []
        pushed_pages: list[int] = []
        for idx, (label, width, height, dark, page, err) in enumerate(opened):
            if page is None:
                measurements.append((None, err))
                continue
            try:
                metrics = page.eval(READ_METRICS_JS)
                measurements.append((metrics, None))
                try:
                    page.eval(PUSH_TRIGGER_JS)
                    pushed_pages.append(idx)
                except Exception:
                    pass
            except Exception as exc:
                measurements.append((None, f"failed to measure ({exc})"))

        if pushed_pages:
            time.sleep(PUSH_WAIT)

        for idx, (label, width, height, dark, page, _) in enumerate(opened):
            theme_name = "dark" if dark else "light"
            check_label = f"{label} [{width}x{height} {theme_name}]"
            metrics, err = measurements[idx]
            if err is not None:
                common.check(check_label, False, err)
                continue
            pushed_total: float | None = None
            if page is not None and idx in pushed_pages:
                try:
                    val = page.eval(READ_SHIFT_TOTAL_JS)
                    if isinstance(val, (int, float)):
                        pushed_total = float(val)
                except Exception:
                    pushed_total = None
            bad = judge_page(metrics, pushed_total, theme_name, width)
            detail = (
                f"shift 0 over {wait_seconds:.1f}s, sw={metrics['sw']}/{metrics['cw']}"
                if not bad
                else " ; ".join(bad)
            )
            common.check(check_label, not bad, detail)
    finally:
        for _, _, _, _, page, _ in opened:
            if page is not None:
                page.close()


def check_working_now(
    browser: cdp.Browser,
    base_url: str,
    timeout: float = 65.0,
) -> None:
    """Interactive case 1: Home page 'Working now' refreshes twice with shift 0."""
    label = "interactive:home-working-now-2-refreshes"
    page = None
    try:
        page = browser.open(f"{base_url}/", 1920, 1080, dark=False, init_js=INIT_OBSERVER_JS, wait_load=True)
        deadline = time.monotonic() + float(timeout)
        state: dict = {"hasBox": False, "ticks": 0, "fetches": 0, "rows": 0}
        while time.monotonic() < deadline:
            state = page.eval(
                r"""(() => {
                    const box = document.getElementById("working-now");
                    const ticks = box ? parseInt(box.getAttribute("data-live-ticks") || "0", 10) : 0;
                    const rows = box ? box.querySelectorAll(".ag-live-row").length : 0;
                    return {
                      hasBox: Boolean(box),
                      ticks: Number.isFinite(ticks) ? ticks : 0,
                      fetches: window.__liveFetches || 0,
                      rows: rows,
                    };
                })()"""
            ) or state
            # Initial fetch (1) + two 20s refreshes (2, 3) => fetches >= 3 and ticks >= 2 (normally 3).
            if state["hasBox"] and state["fetches"] >= 3 and state["ticks"] >= 2:
                break
            time.sleep(0.5)

        time.sleep(0.5)
        metrics = page.eval(READ_METRICS_JS)
        page.eval(PUSH_TRIGGER_JS)
        time.sleep(PUSH_WAIT)
        pushed = page.eval(READ_SHIFT_TOTAL_JS)

        bad: list[str] = []
        if not state.get("hasBox"):
            bad.append("#working-now element missing")
        if int(state.get("fetches") or 0) < 3 or int(state.get("ticks") or 0) < 2:
            bad.append(
                f"did not observe 2 refreshes after load within {timeout:.0f}s "
                f"(fetches={state.get('fetches')}, ticks={state.get('ticks')})"
            )
        bad.extend(judge_page(metrics, pushed, "light", 1920))
        detail = (
            f"fetches={state['fetches']}, ticks={state['ticks']}, active_rows={state['rows']}, shift 0"
            if not bad
            else " ; ".join(bad)
        )
        common.check(label, not bad, detail)
    except Exception as exc:
        common.check(label, False, f"exception: {exc}")
    finally:
        if page is not None:
            page.close()


def check_palette(browser: cdp.Browser, base_url: str) -> None:
    """Interactive case 2: Open Ctrl+K palette and type, shift 0 (incl. hadRecentInput)."""
    label = "interactive:ctrl-k-palette"
    page = None
    try:
        page = browser.open(f"{base_url}/", 1920, 1080, dark=False, init_js=INIT_OBSERVER_JS, wait_load=True)
        time.sleep(1.0)

        before = page.eval(
            r"""(() => {
                const p = document.getElementById("palette");
                return { exists: Boolean(p), hidden: p ? Boolean(p.hidden) : false };
            })()"""
        ) or {}

        page.eval(
            r"""(() => {
                const ev = new KeyboardEvent("keydown", {
                  key: "k", code: "KeyK", ctrlKey: true, bubbles: true, cancelable: true
                });
                document.dispatchEvent(ev);
                return true;
            })()"""
        )

        opened = False
        for _ in range(20):
            opened = bool(page.eval("(() => { const p = document.getElementById('palette'); return Boolean(p && !p.hidden); })()"))
            if opened:
                break
            time.sleep(0.1)

        time.sleep(0.5)  # allow /api/palette fetch to populate rows
        for typed in ("a", "ap", "app"):
            page.eval(
                f"""(() => {{
                    const inp = document.getElementById("palette-input");
                    if (!inp) return false;
                    inp.focus();
                    inp.value = {json.dumps(typed)};
                    inp.dispatchEvent(new Event("input", {{ bubbles: true }}));
                    return true;
                }})()"""
            )
            time.sleep(0.15)

        time.sleep(0.5)
        pal_state = page.eval(
            r"""(() => {
                const p = document.getElementById("palette");
                const inp = document.getElementById("palette-input");
                const rows = [...document.querySelectorAll("#palette-rows li")]
                  .map(li => (li.textContent || "").trim())
                  .filter(Boolean);
                return {
                  visible: Boolean(p && !p.hidden),
                  value: inp ? inp.value : "",
                  rowCount: rows.length,
                  firstRow: rows[0] || "",
                };
            })()"""
        ) or {}

        metrics = page.eval(READ_METRICS_JS)
        # Close palette before observer self-test so .top is unobstructed.
        page.eval(
            r"""(() => {
                document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true, cancelable: true }));
                return true;
            })()"""
        )
        time.sleep(0.1)
        page.eval(PUSH_TRIGGER_JS)
        time.sleep(PUSH_WAIT)
        pushed = page.eval(READ_SHIFT_TOTAL_JS)

        bad: list[str] = []
        if not before.get("exists") or not before.get("hidden"):
            bad.append(f"#palette did not start hidden (before={before})")
        if not opened or not pal_state.get("visible"):
            bad.append("Ctrl+K did not open #palette")
        if pal_state.get("value") != "app":
            bad.append(f"#palette-input value was {pal_state.get('value')!r}, expected 'app'")
        if int(pal_state.get("rowCount") or 0) < 1:
            bad.append("#palette-rows rendered no matching/action rows after typing")
        bad.extend(judge_page(metrics, pushed, "light", 1920))
        detail = (
            f"opened, typed 'app', rows={pal_state.get('rowCount')}, shift 0"
            if not bad
            else " ; ".join(bad)
        )
        common.check(label, not bad, detail)
    except Exception as exc:
        common.check(label, False, f"exception: {exc}")
    finally:
        if page is not None:
            page.close()


def check_rescan(
    browser: cdp.Browser,
    base_url: str,
    fx_cid: str,
    port: int,
    reload_timeout: float = 30.0,
    wait_seconds: float = DEFAULT_WAIT,
) -> None:
    """Interactive case 3: Press Rescan on fx-git Overview and wait for reload, shift 0."""
    label = "interactive:fx-git-overview-rescan-reload"
    page = None
    try:
        url = f"{base_url}/c/{quote(fx_cid, safe='')}"
        page = browser.open(url, 1920, 1080, dark=False, init_js=INIT_OBSERVER_JS, wait_load=True)
        time.sleep(1.5)  # allow initial passive /api/status fetch to record baseline scanned_ts

        pre = page.eval(
            r"""(() => {
                window.__rescanMarker = "before";
                const btn = document.querySelector("[data-rescan]");
                return {
                  hasBtn: Boolean(btn),
                  stamp: window.__docStamp || "",
                  total: window.__ls ? window.__ls.total : -1,
                  entries: window.__ls ? window.__ls.entries : [],
                };
            })()"""
        ) or {}

        bad: list[str] = []
        if not pre.get("hasBtn"):
            common.check(label, False, "[data-rescan] button not found on fx-git Overview")
            return
        pre_shift = float(pre.get("total", -1))
        if pre_shift != 0.0:
            bad.append(f"pre-click layout shift {pre_shift:.5f} ({pre.get('entries')})")

        page.eval("(() => { const b = document.querySelector('[data-rescan]'); if (b) b.click(); return true; })()")

        reloaded = False
        max_pre_reload_shift = max(0.0, pre_shift)
        pre_stamp = str(pre.get("stamp") or "")
        deadline = time.monotonic() + float(reload_timeout)
        while time.monotonic() < deadline:
            try:
                cur = page.eval(
                    r"""(() => ({
                        marker: window.__rescanMarker || null,
                        stamp: window.__docStamp || "",
                        ready: document.readyState,
                        total: window.__ls ? window.__ls.total : 0,
                    }))()""",
                    timeout=3.0,
                )
            except Exception:
                # Expected transiently while the document is mid-reload.
                time.sleep(0.15)
                continue
            if isinstance(cur, dict):
                if cur.get("marker") == "before":
                    max_pre_reload_shift = max(max_pre_reload_shift, float(cur.get("total") or 0.0))
                elif cur.get("marker") is None and cur.get("stamp") and cur.get("stamp") != pre_stamp and cur.get("ready") == "complete":
                    reloaded = True
                    break
            time.sleep(0.15)

        if not reloaded:
            bad.append(f"page did not reload after clicking [data-rescan] within {reload_timeout:.0f}s")
            common.check(label, False, " ; ".join(bad))
            return

        if max_pre_reload_shift != 0.0:
            bad.append(f"layout shift {max_pre_reload_shift:.5f} between clicking Rescan and reload")

        time.sleep(max(0.0, float(wait_seconds)))
        metrics = page.eval(READ_METRICS_JS)
        page.eval(PUSH_TRIGGER_JS)
        time.sleep(PUSH_WAIT)
        pushed = page.eval(READ_SHIFT_TOTAL_JS)

        bad.extend(judge_page(metrics, pushed, "light", 1920))
        detail = (
            f"reloaded cleanly, pre-reload shift 0, post-reload shift 0 over {wait_seconds:.1f}s"
            if not bad
            else " ; ".join(bad)
        )
        common.check(label, not bad, detail)
    except Exception as exc:
        common.check(label, False, f"exception: {exc}")
    finally:
        if page is not None:
            page.close()
        try:
            common.wait_idle(port, timeout=60.0)
        except Exception:
            pass


def run_all(
    port: int = DEFAULT_PORT,
    cdp_port: int | None = None,
    wait_seconds: float = DEFAULT_WAIT,
    batch_size: int = DEFAULT_BATCH,
    only: str = "",
    skip_interactive: bool = False,
    include_cloud: bool = True,
) -> int:
    """Build fixtures, start isolated server, run interactive + static layout checks."""
    tmp = Path(tempfile.mkdtemp(prefix="codestats-layout-"))
    try:
        fx_dir = tmp / "fixtures"
        data_dir = tmp / "data"
        gh_dir = tmp / "fake_gh"
        agy_dir = tmp / "fake_agy"
        gh_dir.mkdir(parents=True, exist_ok=True)
        agy_dir.mkdir(parents=True, exist_ok=True)

        make_fixture.build(fx_dir)
        fx_git = (fx_dir / "fx-git").resolve()
        env = common.fake_env(gh_dir=gh_dir, login="alice", agy_dir=agy_dir)
        base_url = f"http://127.0.0.1:{int(port)}"

        with common.Server(port, data_dir, env=env):
            fx_cid = common.register(port, fx_git)
            cloud_cid: str | None = None
            sample_repo = _discover_sample_repo()
            sample_label = sample_repo.name or "sample-repo"
            if include_cloud:
                if sample_repo.is_dir():
                    cloud_cid = common.register(port, sample_repo)
                else:
                    common.check(f"fixture:{sample_label}", False, "folder does not exist")

            common.wait_idle(port, timeout=1800.0, raise_on_error=True)

            fx_map = _fetch_map_json(port, fx_cid)
            cloud_map = _fetch_map_json(port, cloud_cid) if cloud_cid else None
            routes = build_routes(
                fx_cid,
                fx_map,
                cloud_cid=cloud_cid,
                cloud_map=cloud_map,
                cloud_label=sample_label,
            )
            if only:
                routes = [(lbl, p) for lbl, p in routes if only.lower() in lbl.lower()]

            with cdp.Browser(port=cdp_port, name="layout") as browser:
                # Run interactive cases first while fx-git's notes.txt is < 300 s old (W45-9).
                if not skip_interactive:
                    check_working_now(browser, base_url)
                    check_palette(browser, base_url)
                    check_rescan(browser, base_url, fx_cid, port, wait_seconds=wait_seconds)

                # Static matrix: light batch first, then dark batch (W45-9).
                per_batch = max(1, int(batch_size))
                for dark in THEMES:
                    jobs: list[tuple[str, str, int, int, bool]] = [
                        (lbl, path, w, h, dark)
                        for lbl, path in routes
                        for w, h in VIEWPORTS
                    ]
                    for i in range(0, len(jobs), per_batch):
                        run_static_batch(browser, base_url, jobs[i : i + per_batch], wait_seconds=wait_seconds)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return common.finish()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Headless Brave layout-shift check (PLAN 7.3).")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help="Test server port (>= 8791, default 8791)")
    ap.add_argument("--cdp-port", type=int, default=None, help="Optional Chrome DevTools port (default: auto)")
    ap.add_argument("--wait", type=float, default=DEFAULT_WAIT, help="Seconds to observe layout shifts per page (default 3.0)")
    ap.add_argument("--batch", type=int, default=DEFAULT_BATCH, help="Concurrent tabs per batch (default 4)")
    ap.add_argument("--only", default="", help="Only run static routes whose label contains this substring")
    ap.add_argument("--skip-interactive", action="store_true", help="Skip the 3 interactive cases")
    ap.add_argument("--no-cloud", action="store_true", help="Skip registering the secondary local git repo")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return run_all(
        port=args.port,
        cdp_port=args.cdp_port,
        wait_seconds=args.wait,
        batch_size=args.batch,
        only=args.only,
        skip_interactive=args.skip_interactive,
        include_cloud=not args.no_cloud,
    )


if __name__ == "__main__":
    raise SystemExit(main())
