"""Shared HTML shell, layout helpers, and formatting utilities (CONTRACTS 14)."""
from __future__ import annotations

import html
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Iterable
from urllib.parse import quote

from codestats import store

TABS = [
    "overview",
    "map",
    "folders",
    "activity",
    "risks",
    "graph",
    "stats",
    "trends",
    "loose",
    "lobby",
]

TAB_LABELS = {
    "overview": "Overview",
    "map": "Map",
    "folders": "Folders",
    "activity": "Activity",
    "risks": "Risks",
    "graph": "Graph",
    "stats": "Stats",
    "trends": "Trends",
    "loose": "Loose ends",
    "lobby": "Lobby",
}

GLOBAL_NAV = [
    ("home", "/", "home", "Home"),
    ("parts", "/parts", "parts", "Parts bin"),
    ("shared", "/shared", "shared", "Shared code"),
    ("lobbies", "/lobbies", "lobby", "Lobbies"),
    ("settings", "/settings", "settings", "Settings"),
]

LANG_COLORS = ["#3366ff", "#10b981", "#f59e0b", "#8b5cf6", "#ef4444", "#06b6d4"]

_GITHUB_ORIGIN_RE = re.compile(r"github\.com[:/][^/\s]+/[^/\s]+", re.I)
_ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/)")

_FALLBACK_ICON = '<circle cx="12" cy="12" r="3" fill="currentColor" stroke="none"/>'

ICONS = {
    "code": '<polyline points="8 6 2 12 8 18"/><polyline points="16 6 22 12 16 18"/>',
    "disk": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/>',
    "commit": '<circle cx="12" cy="12" r="3.5"/><line x1="2" y1="12" x2="8.5" y2="12"/><line x1="15.5" y1="12" x2="22" y2="12"/>',
    "flask": '<path d="M9 3h6M10 3v6L4.5 19a1.5 1.5 0 0 0 1.3 2h12.4a1.5 1.5 0 0 0 1.3-2L14 9V3"/><line x1="7" y1="15" x2="17" y2="15"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "search": '<circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.5" y2="16.5"/>',
    "refresh": '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><polyline points="20 4 20 11 13 11"/>',
    "grid": '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/>'
            '<rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><line x1="3" y1="10" x2="21" y2="10"/>'
                '<line x1="8" y1="3" x2="8" y2="7"/><line x1="16" y1="3" x2="16" y2="7"/>',
    "dots": '<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>',
    "branch": '<circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="8" r="2.5"/>'
              '<path d="M6 8.5v7M18 10.5c0 4-6 3-11 6"/>',
    "trend": '<polyline points="3 17 9 11 13 15 21 7"/><polyline points="15 7 21 7 21 13"/>',
    "home": '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20a1 1 0 0 0 1 1h4v-6h4v6h4a1 1 0 0 0 1-1V9.5"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><line x1="12" y1="2" x2="12" y2="5"/><line x1="12" y1="19" x2="12" y2="22"/>'
           '<line x1="4.22" y1="4.22" x2="6.34" y2="6.34"/><line x1="17.66" y1="17.66" x2="19.78" y2="19.78"/>'
           '<line x1="2" y1="12" x2="5" y2="12"/><line x1="19" y1="12" x2="22" y2="12"/>'
           '<line x1="4.22" y1="19.78" x2="6.34" y2="17.66"/><line x1="17.66" y1="6.34" x2="19.78" y2="4.22"/>',
    "moon": '<path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8z"/>',
    "terminal": '<polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/>',
    "editor": '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
    "edit": '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
    "github": '<path d="M9 19c-4.5 1.5-4.5-2.5-6-3m12 6v-3.5c0-1 .1-1.4-.5-2 2.8-.3 5.5-1.4 5.5-6a4.6 4.6 0 0 0-1.3-3.2 '
              '4.2 4.2 0 0 0-.1-3.2s-1.1-.3-3.5 1.3a12.3 12.3 0 0 0-6.2 0C6.5 2.8 5.4 3.1 5.4 3.1a4.2 4.2 0 0 0-.1 3.2 '
              '4.6 4.6 0 0 0-1.3 3.2c0 4.6 2.7 5.7 5.5 6-.6.6-.6 1.2-.5 2V22"/>',
    "external": '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
                '<polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/>',
    "trash": '<polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>'
             '<path d="M10 11v6M14 11v6M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>',
    "x": '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
    "check": '<polyline points="20 6 9 17 4 12"/>',
    "alert": '<path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/>'
             '<line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15 15"/>',
    "users": '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/>'
             '<path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    "user": '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    "bot": '<rect x="3" y="8" width="18" height="12" rx="3"/><line x1="12" y1="3" x2="12" y2="8"/>'
           '<circle cx="9" cy="14" r="1.2"/><circle cx="15" cy="14" r="1.2"/>',
    "sparkle": '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06'
                'a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51'
                ' 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82'
                ' 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82'
                'l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3'
                'a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83'
                'l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    "parts": '<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4'
             'a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/>'
             '<line x1="12" y1="22.08" x2="12" y2="12"/>',
    "shared": '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    "copy": '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    "lobby": '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    "layers": '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/>'
              '<polyline points="2 12 12 17 22 12"/>',
    "file": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/>',
    "link": '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/>'
            '<path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    "activity": '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
    "loose": '<circle cx="12" cy="12" r="9"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>',
    "graph": '<circle cx="5" cy="12" r="2.5"/><circle cx="19" cy="6" r="2.5"/><circle cx="19" cy="18" r="2.5"/>'
             '<line x1="7.3" y1="11" x2="16.7" y2="7"/><line x1="7.3" y1="13" x2="16.7" y2="17"/>',
    "map": '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="11" y1="3" x2="11" y2="21"/>'
           '<line x1="11" y1="12" x2="21" y2="12"/>',
    "play": '<polygon points="6 4 20 12 6 20 6 4"/>',
    "pause": '<rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>',
    "plus": '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
    "arrow-left": '<line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/>',
    "arrow-right": '<line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/>',
    "info": '<circle cx="12" cy="12" r="9"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>',
}

_THEME_BOOT_JS = (
    '<script>(function(){try{'
    'var t=localStorage.getItem("codestats-theme");'
    'if(t!=="dark"&&t!=="light"){'
    't=window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";'
    '}document.documentElement.setAttribute("data-theme",t);'
    '}catch(e){}})();</script>'
)


def esc(text) -> str:
    if text is None:
        return ""
    return html.escape(str(text), quote=True)


def icon(name: str, size: int = 16) -> str:
    sz = max(8, int(round(size)))
    body = ICONS.get(name, _FALLBACK_ICON)
    return (
        f'<svg class="ic" width="{sz}" height="{sz}" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
        f'stroke-linejoin="round" aria-hidden="true">{body}</svg>'
    )


def fmt_bytes(n: float | int | None) -> str:
    if n is None:
        return "–"
    v = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if abs(v) < 1024 or unit == "GB":
            return f"{v:,.0f} {unit}" if unit == "B" else f"{v:,.1f} {unit}"
        v /= 1024
    return f"{v:,.1f} GB"


def compact(n: float | int | None) -> str:
    if n is None:
        return "–"
    v = float(n)
    if abs(v) >= 1_000_000:
        return f"{v / 1_000_000:.1f}M"
    if abs(v) >= 10_000:
        return f"{v / 1000:.1f}K"
    return f"{v:,.0f}"


def split_path(rel: str) -> tuple[str, str]:
    rel = (rel or "").replace("\\", "/")
    d, _, f = rel.rpartition("/")
    return f, d


def rel_time(ts: float | int | None) -> str:
    if ts is None:
        return "–"
    try:
        t = float(ts)
    except (TypeError, ValueError):
        return "–"
    if t <= 0:
        return "–"
    diff = max(0.0, time.time() - t)
    if diff < 60:
        return "just now"
    if diff < 3600:
        m = int(diff // 60)
        return "1 min ago" if m == 1 else f"{m} mins ago"
    if diff < 86400:
        h = int(diff // 3600)
        return "1 hour ago" if h == 1 else f"{h} hours ago"
    if diff < 86400 * 30:
        d = int(diff // 86400)
        return "1 day ago" if d == 1 else f"{d} days ago"
    if diff < 86400 * 365:
        mo = int(diff // (86400 * 30))
        return "1 month ago" if mo == 1 else f"{mo} months ago"
    yr = int(diff // (86400 * 365))
    return "1 year ago" if yr == 1 else f"{yr} years ago"


def day_label(day: str) -> str:
    try:
        dt = datetime.strptime(str(day), "%Y-%m-%d")
        return f"{dt.strftime('%a')} {dt.day} {dt.strftime('%b')}"
    except (TypeError, ValueError):
        return str(day or "–")


def pill(cur: float | None, prev: float | None, invert: bool = False) -> str:
    """Change pill like '▲ 4.2%'. Green means better: up, or down when invert (e.g. TODOs)."""
    if cur is None or prev is None:
        return ""
    if prev == 0:
        return '<span class="pill flat">new</span>' if cur else '<span class="pill flat">0%</span>'
    pct = (cur - prev) / abs(prev) * 100
    if abs(pct) < 0.05:
        return '<span class="pill flat">0%</span>'
    good = (pct > 0) != invert
    return f'<span class="pill {"up" if good else "down"}">{"▲" if pct > 0 else "▼"} {abs(pct):.1f}%</span>'


def bar(percent: float | int | None) -> str:
    try:
        pct = max(0.0, min(100.0, float(percent or 0.0)))
    except (TypeError, ValueError):
        pct = 0.0
    return f'<div class="bar-track" title="{pct:.1f}%"><span class="bar-fill" style="width:{pct:.1f}%"></span></div>'


def grade_badge(grade: str | None, title: str = "") -> str:
    g = (grade or "").strip().upper()
    if g in ("A", "B"):
        cls = "grade grade-good"
    elif g == "C":
        cls = "grade grade-warn"
    elif g in ("D", "F"):
        cls = "grade grade-bad"
    else:
        g = "–"
        cls = "grade grade-none"
    t_attr = f' title="{esc(title)}"' if title else ""
    return f'<span class="{cls}"{t_attr}>{esc(g)}</span>'


def who_badge(name: str, ai: bool = False) -> str:
    label = (name or "").strip() or "Unknown"
    if ai:
        return f'<span class="who who-ai" title="{esc(label)}">{icon("sparkle", 11)}<span>{esc(label)}</span></span>'
    return f'<span class="who" title="{esc(label)}"><span>{esc(label)}</span></span>'


def _mid_ellipsis(path: str, max_len: int = 48) -> str:
    p = (path or "").replace("\\", "/")
    if len(p) <= max_len:
        return p
    head = max(6, int((max_len - 1) * 0.4))
    tail = max(6, (max_len - 1) - head)
    return f"{p[:head]}…{p[-tail:]}"


def file_link(cid: str, path: str, linked: bool = True) -> str:
    p = (path or "").replace("\\", "/")
    shown = _mid_ellipsis(p)
    if not linked or not cid or not p:
        return f'<span class="flink flink-plain" title="{esc(p)}">{esc(shown)}</span>'
    href = f"/c/{quote(str(cid), safe='')}/file?path={quote(p, safe='')}"
    return f'<a class="flink" href="{href}" title="{esc(p)}">{esc(shown)}</a>'


def _safe_load_cards() -> list[dict]:
    fn = getattr(store, "load_cards", None)
    if callable(fn):
        try:
            cards = list(fn())
            return sorted(cards, key=lambda c: ((c.get("name") or "").lower(), c.get("cid") or ""))
        except Exception:
            return []
    out = []
    try:
        for p in store.load_recent():
            out.append({
                "cid": store.codebase_id(p),
                "name": Path(p).name or p,
                "root": p,
                "scanned_ts": None,
                "missing": not Path(p).is_dir(),
            })
    except Exception:
        return []
    return sorted(out, key=lambda c: ((c.get("name") or "").lower(), c.get("cid") or ""))


def _safe_load_json(cid: str, name: str) -> dict | None:
    fn = getattr(store, "load_json", None)
    if not callable(fn):
        return None
    try:
        data = fn(cid, name)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _safe_load_scan(cid: str) -> dict | None:
    fn = getattr(store, "load_scan", None)
    if callable(fn):
        try:
            data = fn(cid)
            return data if isinstance(data, dict) else None
        except Exception:
            return None
    return _safe_load_json(cid, "core")


def _safe_root_for(cid: str) -> str:
    fn = getattr(store, "root_for", None)
    if callable(fn):
        try:
            r = fn(cid)
            if r:
                return str(r)
        except Exception:
            pass
    try:
        for p in store.load_recent():
            if store.codebase_id(p) == cid:
                return p
    except Exception:
        pass
    return ""


def _is_worktree_path(core: dict | None, path: str) -> bool:
    if not path:
        return False
    norm = path.replace("\\", "/").rstrip("/").lower()
    if core and isinstance(core.get("git"), dict):
        for wt in core["git"].get("worktrees") or []:
            if isinstance(wt, (list, tuple)) and wt:
                wt_norm = str(wt[0]).replace("\\", "/").rstrip("/").lower()
                if wt_norm == norm:
                    return True
    return bool(_ABS_PATH_RE.match(path))


def open_buttons(cid: str, path: str = "", worktree: bool = False) -> str:
    core = _safe_load_scan(cid)
    origin = ""
    if core and isinstance(core.get("git"), dict):
        origin = str(core["git"].get("origin") or "")
    if not origin:
        card_data = _safe_load_json(cid, "card")
        if card_data:
            origin = str(card_data.get("origin") or "")

    is_wt = bool(worktree) or (bool(path) and _is_worktree_path(core, path))
    has_gh = bool(_GITHUB_ORIGIN_RE.search(origin)) and not is_wt
    p_attr = esc(path)
    cid_attr = esc(cid)

    if path and not is_wt:
        exp_kind = "reveal"
        exp_label = "Reveal"
        exp_title = "Reveal file in Explorer"
    else:
        exp_kind = "folder"
        exp_label = "Folder"
        exp_title = "Open folder in Explorer"

    gh_dis = "" if has_gh else ' disabled aria-disabled="true"'
    gh_title = "Open on GitHub" if has_gh else "No GitHub repository linked"

    return (
        f'<div class="open-btns">'
        f'<button type="button" class="chip open-btn" data-open="{exp_kind}" data-id="{cid_attr}" data-path="{p_attr}" title="{exp_title}">'
        f'{icon("folder", 14)}<span>{exp_label}</span></button>'
        f'<button type="button" class="chip open-btn" data-open="editor" data-id="{cid_attr}" data-path="{p_attr}" title="Open in editor">'
        f'{icon("editor", 14)}<span>Editor</span></button>'
        f'<button type="button" class="chip open-btn" data-open="terminal" data-id="{cid_attr}" data-path="{p_attr}" title="Open terminal">'
        f'{icon("terminal", 14)}<span>Terminal</span></button>'
        f'<button type="button" class="chip open-btn" data-open="github" data-id="{cid_attr}" data-path="{p_attr}" title="{gh_title}"{gh_dis}>'
        f'{icon("github", 14)}<span>GitHub</span></button>'
        f'</div>'
    )


def card(title: str, body: str, sub: str = "", cls: str = "", height: int | None = None) -> str:
    classes = ["card"]
    if cls:
        classes.append(cls)
    style = ""
    if height is not None:
        h = int(round(height))
        style = f' style="height:{h}px"'
        if h <= 130 and "card-compact" not in cls:
            classes.append("card-compact")
    head = ""
    if title or sub:
        sub_html = f'<div class="cs">{sub}</div>' if sub else ""
        head = f'<div class="ct"><span class="ct-title">{esc(title)}</span>{sub_html}</div>'
    return (
        f'<section class="{esc(" ".join(classes))}"{style}>'
        f'{head}<div class="card-body">{body or ""}</div></section>'
    )


def kpi(title: str, icon_name: str, value: str, pill_html: str = "", foot: str = "") -> str:
    foot_html = foot if foot else "&nbsp;"
    return (
        f'<div class="card kpi">'
        f'<div class="kt"><span class="kt-label">{esc(title)}</span>'
        f'<span class="ki">{icon(icon_name, 16)}</span></div>'
        f'<div class="kv"><span class="kv-val">{value}</span>{pill_html or ""}</div>'
        f'<div class="kf">{foot_html}</div>'
        f'</div>'
    )


def table(
    headers: Iterable,
    rows: Iterable,
    table_id: str = "",
    sortable: bool = False,
    rows_fixed: int | None = None,
    empty: str = "",
) -> str:
    hdr_list: list[tuple[str, str]] = []
    for h in headers:
        if isinstance(h, (list, tuple)) and len(h) >= 2:
            hdr_list.append((str(h[0]), str(h[1] or "")))
        else:
            hdr_list.append((str(h), ""))

    row_list = list(rows)
    ncols = max(1, len(hdr_list))

    th_cells = []
    for label, cls in hdr_list:
        cls_attr = f' class="{esc(cls)}"' if cls else ""
        sort_attrs = ' tabindex="0" role="button"' if sortable else ""
        th_cells.append(f"<th{cls_attr}{sort_attrs}>{esc(label)}</th>")
    thead = f"<thead><tr>{''.join(th_cells)}</tr></thead>"

    tr_parts: list[str] = []
    if not row_list and empty:
        tr_parts.append(
            f'<tr class="tbl-empty"><td colspan="{ncols}" class="muted center">{esc(empty)}</td></tr>'
        )
        if rows_fixed is not None:
            pad_needed = max(0, int(rows_fixed) - 1)
            pad_tds = "".join(
                f'<td{f" class=\"{esc(cls)}\"" if cls else ""}>&nbsp;</td>' for _, cls in hdr_list
            )
            for _ in range(pad_needed):
                tr_parts.append(f'<tr class="pad-row" data-pad="1">{pad_tds}</tr>')
    else:
        for row in row_list:
            tds: list[str] = []
            for idx, cell in enumerate(row):
                col_cls = hdr_list[idx][1] if idx < len(hdr_list) else ""
                cls_attr = f' class="{esc(col_cls)}"' if col_cls else ""
                if isinstance(cell, (list, tuple)) and len(cell) == 2:
                    cell_html, sort_val = cell
                    if sort_val is None:
                        dv = ' data-v=""'
                    else:
                        dv = f' data-v="{esc(sort_val)}"'
                else:
                    cell_html = cell
                    dv = ""
                tds.append(f"<td{cls_attr}{dv}>{'' if cell_html is None else cell_html}</td>")
            tr_parts.append(f"<tr>{''.join(tds)}</tr>")

        if rows_fixed is not None:
            pad_needed = max(0, int(rows_fixed) - len(row_list))
            if pad_needed > 0:
                pad_tds = "".join(
                    f'<td{f" class=\"{esc(cls)}\"" if cls else ""}>&nbsp;</td>' for _, cls in hdr_list
                )
                for _ in range(pad_needed):
                    tr_parts.append(f'<tr class="pad-row" data-pad="1">{pad_tds}</tr>')

    id_attr = f' id="{esc(table_id)}"' if table_id else ""
    sort_attr = ' data-sort="1"' if sortable else ""
    return f'<div class="tbl-wrap"><table{id_attr}{sort_attr}>{thead}<tbody>{"".join(tr_parts)}</tbody></table></div>'


def scroll_list(rows_html: str | Iterable[str], height: int) -> str:
    if isinstance(rows_html, str):
        inner = rows_html
    else:
        inner = "".join(str(x) for x in rows_html)
    h = int(round(height))
    return f'<div class="scroll-list" style="height:{h}px">{inner}</div>'


def skeleton(height: int) -> str:
    h = int(round(height))
    return (
        f'<div class="skel" style="height:{h}px" aria-hidden="true">'
        f'<div class="skel-bar"></div><div class="skel-bar short"></div></div>'
    )


def empty(text: str, height: int | None = None) -> str:
    style = f' style="height:{int(round(height))}px"' if height is not None else ""
    return f'<div class="empty-box muted"{style}>{esc(text)}</div>'


def _grade_tip_for(cid: str, card_data: dict | None = None) -> str:
    try:
        from codestats.analyzers import health as health_mod

        fn = getattr(store, "load_analysis", None)
        hdata = fn(cid, "health") if callable(fn) else None
        if isinstance(hdata, dict):
            return health_mod.drivers_tooltip(hdata)
    except Exception:
        pass
    if isinstance(card_data, dict) and card_data.get("grade") and isinstance(card_data.get("score"), (int, float)):
        return f"Grade {card_data['grade']} ({int(card_data['score'])}/100)"
    return ""


def page_head(cid: str, tab: str = "") -> str:
    card_data = _safe_load_json(cid, "card") or {}
    root = str(card_data.get("root") or _safe_root_for(cid) or "")
    name = str(card_data.get("name") or (Path(root).name if root else "") or cid)
    grade = card_data.get("grade")
    grade_tip = _grade_tip_for(cid, card_data)
    scanned_ts = card_data.get("scanned_ts")
    ts_attr = "" if scanned_ts is None else str(scanned_ts)

    tabs_html = []
    cid_q = quote(str(cid), safe="")
    for t in TABS:
        href = f"/c/{cid_q}" if t == "overview" else f"/c/{cid_q}/{t}"
        on = " on" if t == tab else ""
        aria = ' aria-current="page"' if t == tab else ""
        tabs_html.append(f'<a class="tab{on}" href="{href}"{aria}>{esc(TAB_LABELS[t])}</a>')

    return (
        f'<header class="page-head">'
        f'<div class="ph-top">'
        f'<div class="ph-id">'
        f'<div class="ph-title-row">'
        f'<span class="live-dot" data-live-dot="{esc(cid)}"></span>'
        f'<h1 class="ph-name" title="{esc(name)}">{esc(name)}</h1>'
        f'{grade_badge(grade, title=grade_tip)}'
        f'</div>'
        f'<div class="ph-path muted" title="{esc(root)}">{esc(root or "Unknown folder")}</div>'
        f'</div>'
        f'<div class="ph-actions">'
        f'{open_buttons(cid)}'
        f'<div class="ph-scan">'
        f'<div class="status" data-status="{esc(cid)}" data-scanned-ts="{esc(ts_attr)}"></div>'
        f'<button type="button" class="btn" data-rescan="{esc(cid)}">{icon("refresh", 14)}<span>Rescan</span></button>'
        f'</div>'
        f'</div>'
        f'</div>'
        f'<nav class="tabs" aria-label="Codebase sections">{"".join(tabs_html)}</nav>'
        f'</header>'
    )


def _normalize_script_name(name: str) -> str:
    s = (name or "").strip().lstrip("/")
    if s.startswith("static/"):
        s = s[len("static/"):]
    return s


def shell(
    title: str,
    content: str,
    active_id: str = "",
    search_value: str = "",
    extra_css: str = "",
    scripts: Iterable[str] = (),
) -> str:
    cards = _safe_load_cards()

    global_links = []
    mob_global = []
    for nav_id, href, ic, label in GLOBAL_NAV:
        on = " on" if active_id == nav_id else ""
        sel = " selected" if active_id == nav_id else ""
        global_links.append(
            f'<a class="nav{on}" href="{href}">{icon(ic, 16)}<span class="nav-name">{esc(label)}</span></a>'
        )
        mob_global.append(f'<option value="{href}"{sel}>{esc(label)}</option>')

    cb_links = []
    mob_cbs = []
    for c in cards:
        cid = str(c.get("cid") or "")
        if not cid:
            continue
        root = str(c.get("root") or "")
        name = str(c.get("name") or (Path(root).name if root else "") or cid)
        grade = c.get("grade")
        grade_tip = _grade_tip_for(cid, c)
        href = f"/c/{quote(cid, safe='')}"
        on = " on" if active_id == cid else ""
        sel = " selected" if active_id == cid else ""
        cb_links.append(
            f'<a class="nav nav-cb{on}" href="{href}">'
            f'<span class="live-dot" data-live-dot="{esc(cid)}"></span>'
            f'<span class="nav-name" title="{esc(root)}">{esc(name)}</span>'
            f'{grade_badge(grade, title=grade_tip)}</a>'
        )
        mob_cbs.append(f'<option value="{href}"{sel}>{esc(name)}</option>')

    side_cbs_html = "".join(cb_links) or '<p class="muted navempty">No codebases yet.</p>'
    mob_cb_group = f'<optgroup label="Codebases">{"".join(mob_cbs)}</optgroup>' if mob_cbs else ""

    script_list: list[str] = []
    for raw in ("app.js", "palette.js", "live.js", *scripts):
        s = _normalize_script_name(raw)
        if s and s not in script_list:
            script_list.append(s)
    scripts_html = "".join(f'<script src="/static/{esc(s)}"></script>' for s in script_list)

    palette_rows = "".join(
        f'<li class="palette-row{" palette-action" if i == 10 else ""}" data-idx="{i}"></li>'
        for i in range(11)
    )

    extra_style = f"<style>{extra_css}</style>" if extra_css else ""
    page_title = title if (title and "codestats" in title.lower()) else (f"{title} · codestats" if title else "codestats")
    search_text = search_value if search_value else "Search code, files, codebases…"
    search_cls = "palette-btn-text has-val" if search_value else "palette-btn-text"

    return (
        f'<!doctype html><html lang="en"><head>'
        f'<meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{esc(page_title)}</title>'
        f'{_THEME_BOOT_JS}'
        f'<link rel="stylesheet" href="/static/app.css">'
        f'{extra_style}'
        f'</head><body>'
        f'<div class="app">'
        f'<aside class="side">'
        f'<a class="logo" href="/"><span class="mark">{icon("grid", 15)}</span><span>codestats</span></a>'
        f'<nav class="side-global" aria-label="Main">{"".join(global_links)}</nav>'
        f'<div class="navlabel-row"><span class="navlabel">Codebases</span>'
        f'<button type="button" class="grade-help-link" data-grade-help title="What the A–F health grades mean and how they are scored">Grade ?</button></div>'
        f'<nav class="side-list" aria-label="Codebases">{side_cbs_html}</nav>'
        f'</aside>'
        f'<div class="main">'
        f'<div class="top">'
        f'<select class="mob-nav" data-mobile-nav aria-label="Navigate">{"".join(mob_global)}{mob_cb_group}</select>'
        f'<button type="button" class="palette-btn" data-palette-open aria-label="Search or jump (Ctrl+K)">'
        f'{icon("search", 15)}<span class="{search_cls}">{esc(search_text)}</span><kbd>Ctrl+K</kbd>'
        f'</button>'
        f'<div class="topr">'
        f'<button type="button" class="icon-btn" data-theme-toggle title="Toggle dark mode" aria-label="Toggle dark mode">'
        f'<span class="ic-sun">{icon("sun", 16)}</span><span class="ic-moon">{icon("moon", 16)}</span>'
        f'</button>'
        f'</div>'
        f'</div>'
        f'<main class="content">{content or ""}</main>'
        f'</div>'
        f'</div>'
        f'<div id="toast" class="toast" role="status" aria-live="polite"></div>'
        f'<div id="palette" class="palette-overlay" hidden>'
        f'<div class="palette-box" role="dialog" aria-modal="true" aria-label="Command palette">'
        f'<div class="palette-head">'
        f'{icon("search", 16)}'
        f'<input id="palette-input" type="text" placeholder="Jump to codebase, file, page, or search code…" autocomplete="off" spellcheck="false">'
        f'<kbd>Esc</kbd>'
        f'</div>'
        f'<ol id="palette-rows" class="palette-rows">{palette_rows}</ol>'
        f'</div>'
        f'</div>'
        f'<div id="grade-help" class="palette-overlay" hidden>'
        f'<div class="grade-modal-box" role="dialog" aria-modal="true" aria-label="How health grades work">'
        f'<div class="grade-modal-head">'
        f'<div><strong>How code health grades work</strong>'
        f'<div class="muted small">Starts at 100 points and deducts across 7 automated checks</div></div>'
        f'<button type="button" class="chip sm" data-grade-help-close>Close</button>'
        f'</div>'
        f'<div class="grade-modal-body">'
        f'<div class="grade-scale-list">'
        f'<div class="grade-scale-row">{grade_badge("A")}<span><b>88 – 100</b> · Well-tested (30%+ test/code), low tangle &amp; duplication, backed up on git remote, clean working tree. <i>(Untested code caps at 82 = B.)</i></span></div>'
        f'<div class="grade-scale-row">{grade_badge("B")}<span><b>74 – 87</b> · Healthy codebase with light test coverage, modest complexity, or minor loose ends.</span></div>'
        f'<div class="grade-scale-row">{grade_badge("C")}<span><b>58 – 73</b> · Active working project with low tests, moderate complexity/loops, or local-only non-git files.</span></div>'
        f'<div class="grade-scale-row">{grade_badge("D")}<span><b>42 – 57</b> · Heavy technical debt — large copy-pasted blocks, pervasive tangled functions, or big unpushed backlog.</span></div>'
        f'<div class="grade-scale-row">{grade_badge("F")}<span><b>0 – 41</b> · Severe risk — hardcoded app secrets combined with heavy duplication, tangle, or broken hygiene.</span></div>'
        f'<div class="grade-scale-row">{grade_badge(None)}<span><b>Unscored</b> · Not scanned yet, missing folder, or 0 lines of source code (JSON/Markdown/data only).</span></div>'
        f'</div>'
        f'<div class="grade-rubric-title">What goes into the 100 points</div>'
        f'<table class="grade-rubric-tbl">'
        f'<thead><tr><th>Check</th><th class="r">Max deduction</th><th>How it is measured</th></tr></thead>'
        f'<tbody>'
        f'<tr><td><b>Possible secrets</b></td><td class="r">−20</td><td>−10 per hardcoded key/password in app code (test/smoke folders ignored)</td></tr>'
        f'<tr><td><b>Automated tests</b></td><td class="r">−18</td><td>Ratio of test lines to source lines (0 deduction at 0.30+; −18 when 0 tests)</td></tr>'
        f'<tr><td><b>Tangled functions</b></td><td class="r">−18</td><td>Share of functions with branching score &gt; 10 (first 5% free; −18 at 50%+)</td></tr>'
        f'<tr><td><b>Duplicated code</b></td><td class="r">−18</td><td>Share of code lines repeated in copy-pasted blocks ≥ 8 lines (−18 at 24%+)</td></tr>'
        f'<tr><td><b>Git &amp; loose ends</b></td><td class="r">−10</td><td>−9 if not in git; else −2..4 uncommitted, −2..4 unpushed, −4 no remote backup</td></tr>'
        f'<tr><td><b>Busy untested files</b></td><td class="r">−8</td><td>−0.5 per frequently-edited large file with no matching test (up to 16 files)</td></tr>'
        f'<tr><td><b>Import loops</b></td><td class="r">−8</td><td>−1.5 per circular import loop between internal modules</td></tr>'
        f'</tbody></table>'
        f'<div class="muted small">Tip: hover any grade badge for its exact point breakdown, or open a codebase&#39;s Overview tab for clickable links to each finding.</div>'
        f'</div>'
        f'</div>'
        f'</div>'
        f'{scripts_html}'
        f'</body></html>'
    )
