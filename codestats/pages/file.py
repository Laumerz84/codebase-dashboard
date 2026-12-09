"""Codebase File page: /c/<cid>/file?path= (PAGES 14, CONTRACTS 11/13/14, R8/R11/R12/R23/R25/R41/R53-R54).

Approved page details (R0b, R11, R12, R25, R53-R54, W39-9, W39-10):
- Never-scanned codebase (`store.load_scan(cid)` is None): return HTTP 200 with the same
  fixed-height layout filled with `ui.empty("Not scanned yet.")` blocks (zero CLS).
- Scanned codebase with unknown/non-code path (`filehist.file_history` returns None):
  return `None` so `server.py` sends HTTP 404 inside the normal shell (R11).
- `size_series` with fewer than 2 points renders `ui.empty("Not enough history yet.")` inside
  the fixed 240 px card (W39-9).
- "Repeated lines" shows `dup_lines` and matching blocks from `store.load_analysis(cid, "duplicates")`
  linking partner files via `ui.file_link(..., linked=p in code_paths)` inside a 200 px card,
  with empty state "No repeated lines found." (W39-10, R12).
- Commit rows show the author badge and, when a helper is present, the helper badge too (R53-R54).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from codestats import charts_trend, filehist, store, ui
from codestats.config import TEST_RE

CSS = """
.file-page {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.file-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 16px;
  padding: 14px 18px;
  min-height: 76px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 14px;
  box-shadow: var(--shadow);
  min-width: 0;
}
.file-head-left {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
  flex: 1 1 220px;
}
.file-path {
  margin: 0;
  font-family: var(--mono);
  font-size: 15px;
  font-weight: 600;
  line-height: 22px;
  height: 22px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.file-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12.5px;
  color: var(--muted);
  min-width: 0;
}
.file-dir-link {
  color: var(--accent);
  font-family: var(--mono);
  font-size: 12px;
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  display: inline-block;
  vertical-align: bottom;
}
.file-dir-link:hover {
  text-decoration: underline;
}
.file-head-actions {
  display: flex;
  align-items: center;
  flex: 0 1 auto;
  min-width: 0;
}
.file-card .empty-box {
  flex: 1 1 auto;
  min-height: 0;
}
.file-chart-wrap {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
}
.file-who-list {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-wrap: nowrap;
}
.file-subj {
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.file-fn-cell {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 260px;
  min-width: 0;
}
.file-fn-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--mono);
  font-size: 12.5px;
  font-weight: 500;
}
.diff-add {
  color: var(--green);
  font-weight: 600;
}
.diff-del {
  color: var(--red);
  font-weight: 600;
}
.file-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.file-list-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  height: 30px;
  padding: 0 6px;
  border-radius: 7px;
  min-width: 0;
  border-bottom: 1px solid var(--line);
}
.file-list-item:last-child {
  border-bottom: 0;
}
.file-dup-match {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 240px;
  min-width: 0;
}
@media (max-width: 760px) {
  .file-head {
    padding: 12px 14px;
  }
  .file-subj {
    max-width: 160px;
  }
  .file-fn-cell {
    max-width: 170px;
  }
}
"""


def _norm_path(path: str) -> str:
    if not isinstance(path, str):
        return ""
    norm = path.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def _mid_ellipsis(path: str, max_len: int = 64) -> str:
    p = (path or "").replace("\\", "/")
    if len(p) <= max_len:
        return p
    head = max(8, int((max_len - 1) * 0.4))
    tail = max(8, (max_len - 1) - head)
    return f"{p[:head]}…{p[-tail:]}"


def _codebase_name(cid: str, scan: dict[str, Any] | None) -> str:
    if isinstance(scan, dict) and scan.get("name"):
        return str(scan["name"])
    root = store.root_for(cid)
    return Path(root).name if root else cid


def _file_head(
    cid: str,
    rel_path: str,
    language: str,
    lines_text: str,
    scanned: bool,
) -> str:
    shown_path = _mid_ellipsis(rel_path) if rel_path else "Not scanned yet"
    title_attr = rel_path if rel_path else "Not scanned yet"
    _, folder = ui.split_path(rel_path) if rel_path else ("", "")
    cid_q = quote(str(cid), safe="")
    folder_html = ""
    if scanned and rel_path:
        folder_label = folder if folder else "root"
        dir_href = f"/c/{cid_q}/folders?dir={quote(folder, safe='')}"
        folder_html = (
            f'<span class="muted">in</span> '
            f'<a class="file-dir-link" href="{dir_href}" title="{ui.esc(folder_label)}">'
            f'{ui.esc(_mid_ellipsis(folder_label, 36))}</a>'
        )
    open_html = ui.open_buttons(cid, rel_path if scanned else "")
    return (
        f'<section class="file-head">'
        f'<div class="file-head-left">'
        f'<h2 class="file-path" title="{ui.esc(title_attr)}">{ui.esc(shown_path)}</h2>'
        f'<div class="file-meta">'
        f'<span class="lang">{ui.esc(language)}</span>'
        f'<span class="num">{ui.esc(lines_text)}</span>'
        f'{folder_html}'
        f'</div>'
        f'</div>'
        f'<div class="file-head-actions">{open_html}</div>'
        f'</section>'
    )


def _size_card(size_series: list[Any], scanned: bool) -> str:
    if not scanned:
        return ui.card("Size over time", ui.empty("Not scanned yet."), cls="file-card", height=240)
    if len(size_series) < 2:
        return ui.card(
            "Size over time",
            ui.empty("Not enough history yet."),
            sub="needs at least two commits",
            cls="file-card",
            height=240,
        )
    chart_html = charts_trend.line_chart(size_series, fmt=ui.compact, height=160)
    sub = f"{len(size_series):,} commits"
    return ui.card(
        "Size over time",
        f'<div class="file-chart-wrap">{chart_html}</div>',
        sub=ui.esc(sub),
        cls="file-card",
        height=240,
    )


def _commits_card(commits: list[Any], scanned: bool) -> str:
    if not scanned:
        return ui.card("Last commits", ui.empty("Not scanned yet."), cls="file-card", height=300)
    if not commits:
        return ui.card(
            "Last commits",
            ui.empty("No git commits recorded for this file."),
            cls="file-card",
            height=300,
        )
    rows: list[list[Any]] = []
    for row in commits:
        if not isinstance(row, (list, tuple)) or len(row) < 8:
            continue
        h, ts, author, helper, ai, subject, added, removed = row[:8]
        when_html = f'<span class="muted small" title="{ui.esc(h)}">{ui.esc(ui.rel_time(ts))}</span>'
        badges = ui.who_badge(str(author or ""), False)
        if helper:
            badges += ui.who_badge(str(helper), bool(ai))
        who_html = f'<div class="file-who-list">{badges}</div>'
        subj_str = str(subject or "")
        subj_html = f'<div class="file-subj" title="{ui.esc(subj_str)}">{ui.esc(subj_str or "–")}</div>'
        add_n = int(added or 0)
        rem_n = int(removed or 0)
        diff_html = f'<span class="diff-add">+{add_n:,}</span> <span class="diff-del">−{rem_n:,}</span>'
        rows.append([when_html, who_html, subj_html, diff_html])

    tbl = ui.table(
        [("When", ""), ("Who", ""), ("Subject", ""), ("+/−", "r")],
        rows,
        empty="No git commits recorded for this file.",
    )
    sub = f"showing {len(rows)}"
    return ui.card("Last commits", tbl, sub=ui.esc(sub), cls="file-card", height=300)


def _tangle_pill(score: int) -> str:
    if score > 15:
        return f'<span class="pill hot3">{score:,}</span>'
    if score > 10:
        return f'<span class="pill hot2">{score:,}</span>'
    return f'<span class="num">{score:,}</span>'


def _functions_card(functions: list[Any], scanned: bool) -> str:
    if not scanned:
        return ui.card("Functions by tangle", ui.empty("Not scanned yet."), cls="file-card", height=300)
    if not functions:
        return ui.card(
            "Functions by tangle",
            ui.empty("No functions measured in this file."),
            cls="file-card",
            height=300,
        )
    rows: list[list[Any]] = []
    for row in functions:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        _, fn_name, line_no, length, score, exact = row[:6]
        name_str = str(fn_name or "")
        est = ' <span class="tag">estimated</span>' if not exact else ""
        fn_html = (
            f'<div class="file-fn-cell">'
            f'<span class="file-fn-name" title="{ui.esc(name_str)}">{ui.esc(name_str or "–")}</span>'
            f'{est}</div>'
        )
        rows.append([
            fn_html,
            f'<span class="muted">{int(line_no or 0):,}</span>',
            f"{int(length or 0):,}",
            _tangle_pill(int(score or 0)),
        ])

    tbl = ui.table(
        [("Function", ""), ("Line", "r"), ("Lines", "r"), ("Tangle", "r")],
        rows,
        empty="No functions measured in this file.",
    )
    unit = "function" if len(rows) == 1 else "functions"
    return ui.card("Functions by tangle", tbl, sub=ui.esc(f"{len(rows):,} {unit}"), cls="file-card", height=300)


def _together_card(
    cid: str,
    together: list[Any],
    code_paths: frozenset[str],
    scanned: bool,
) -> str:
    if not scanned:
        return ui.card(
            "Changes together with",
            ui.empty("Not scanned yet."),
            sub="files often changed in the same commits",
            cls="file-card",
            height=280,
        )
    rows: list[list[Any]] = []
    for row in together[:5]:
        if not isinstance(row, (list, tuple)) or len(row) < 3:
            continue
        other, times, strength = str(row[0]), int(row[1] or 0), float(row[2] or 0.0)
        pct = round(strength * 100)
        rows.append([
            ui.file_link(cid, other, linked=(other in code_paths)),
            f"{times:,}",
            f"{pct}%",
        ])

    tbl = ui.table(
        [("File", ""), ("Times together", "r"), ("How often", "r")],
        rows,
        rows_fixed=5,
        empty="No files frequently change with this one.",
    )
    return ui.card(
        "Changes together with",
        tbl,
        sub="last 365 days",
        cls="file-card",
        height=280,
    )


def _path_list_card(
    title: str,
    cid: str,
    paths: list[str],
    code_paths: frozenset[str],
    empty_text: str,
    scanned: bool,
    height: int = 200,
) -> str:
    if not scanned:
        return ui.card(title, ui.empty("Not scanned yet."), cls="file-card", height=height)
    if not paths:
        return ui.card(title, ui.empty(empty_text), sub="0", cls="file-card", height=height)
    items = [
        f'<li class="file-list-item">{ui.file_link(cid, p, linked=(p in code_paths))}</li>'
        for p in paths
    ]
    body = f'<ul class="file-list">{"".join(items)}</ul>'
    return ui.card(title, body, sub=ui.esc(f"{len(paths):,}"), cls="file-card", height=height)


def _matching_dup_blocks(cid: str, norm_path: str) -> list[tuple[int, int, str, int]]:
    """Return [(lines, local_line, other_path, other_line), ...] for blocks touching norm_path."""
    dups = store.load_analysis(cid, "duplicates")
    blocks = dups.get("blocks") if isinstance(dups, dict) else None
    if not isinstance(blocks, list):
        return []
    found: list[tuple[int, int, str, int]] = []
    for blk in blocks:
        if not isinstance(blk, (list, tuple)) or len(blk) < 5:
            continue
        pa, la, pb, lb, lines = str(blk[0]), int(blk[1] or 0), str(blk[2]), int(blk[3] or 0), int(blk[4] or 0)
        if pa == norm_path:
            found.append((lines, la, pb, lb))
        elif pb == norm_path:
            found.append((lines, lb, pa, la))
    return found


def _duplicates_card(
    cid: str,
    norm_path: str,
    dup_lines: int,
    code_paths: frozenset[str],
    scanned: bool,
) -> str:
    if not scanned:
        return ui.card("Repeated lines", ui.empty("Not scanned yet."), cls="file-card", height=200)

    blocks = _matching_dup_blocks(cid, norm_path)
    unit = "line" if dup_lines == 1 else "lines"
    sub = f"{dup_lines:,} repeated {unit}"

    if not blocks and dup_lines <= 0:
        return ui.card("Repeated lines", ui.empty("No repeated lines found."), sub=ui.esc(sub), cls="file-card", height=200)

    if not blocks:
        return ui.card(
            "Repeated lines",
            ui.empty(f"{dup_lines:,} repeated {unit} (outside the top 100 blocks)."),
            sub=ui.esc(sub),
            cls="file-card",
            height=200,
        )

    rows: list[list[Any]] = []
    for lines, local_line, other_path, other_line in blocks:
        if other_path == norm_path:
            match_html = f'<span class="muted">this file</span><span class="mono small muted">:{other_line:,}</span>'
        else:
            match_html = (
                f'<div class="file-dup-match">'
                f'{ui.file_link(cid, other_path, linked=(other_path in code_paths))}'
                f'<span class="mono small muted">:{other_line:,}</span>'
                f'</div>'
            )
        rows.append([
            f"{lines:,}",
            f'<span class="mono small muted">L{local_line:,}</span>',
            match_html,
        ])

    tbl = ui.table(
        [("Lines", "r"), ("Here", "r"), ("Matches", "")],
        rows,
        empty="No repeated lines found.",
    )
    return ui.card("Repeated lines", tbl, sub=ui.esc(sub), cls="file-card", height=200)


def render(cid: str, path: str = "") -> str | None:
    """Render /c/<cid>/file?path=, or None (404) if scanned and path is unknown."""
    scan = store.load_scan(cid)
    cb_name = _codebase_name(cid, scan)

    if scan is None:
        norm = _norm_path(path)
        head = ui.page_head(cid, "")
        file_bar = _file_head(cid, norm, "–", "– lines", scanned=False)
        empty_paths: frozenset[str] = frozenset()
        body = (
            f'{head}<div class="file-page">'
            f'{file_bar}'
            f'{_size_card([], scanned=False)}'
            f'<div class="grid-2">'
            f'{_commits_card([], scanned=False)}'
            f'{_functions_card([], scanned=False)}'
            f'</div>'
            f'{_together_card(cid, [], empty_paths, scanned=False)}'
            f'<div class="grid-2">'
            f'{_path_list_card("Imports", cid, [], empty_paths, "", scanned=False, height=200)}'
            f'{_path_list_card("Imported by", cid, [], empty_paths, "", scanned=False, height=200)}'
            f'</div>'
            f'<div class="grid-2">'
            f'{_path_list_card("Tests for it", cid, [], empty_paths, "", scanned=False, height=200)}'
            f'{_duplicates_card(cid, norm, 0, empty_paths, scanned=False)}'
            f'</div>'
            f'</div>'
        )
        title = f"{ui.split_path(norm)[0] or 'File'} · {cb_name}"
        return ui.shell(title, body, active_id=cid, extra_css=CSS)

    data = filehist.file_history(cid, path)
    if data is None:
        return None

    norm = str(data.get("path") or _norm_path(path))
    language = str(data.get("language") or "Code")
    lines = int(data.get("lines") or 0)
    commits = data.get("commits") if isinstance(data.get("commits"), list) else []
    size_series = data.get("size_series") if isinstance(data.get("size_series"), list) else []
    functions = data.get("functions") if isinstance(data.get("functions"), list) else []
    together = data.get("together") if isinstance(data.get("together"), list) else []
    dup_lines = int(data.get("dup_lines") or 0)
    tests = data.get("tests") if isinstance(data.get("tests"), list) else []
    imports_out = data.get("imports") if isinstance(data.get("imports"), list) else []
    imported_by = data.get("imported_by") if isinstance(data.get("imported_by"), list) else []

    code_paths = store.code_paths(cid)
    line_unit = "line of code" if lines == 1 else "lines of code"
    tests_empty = "This is a test file." if TEST_RE.search(norm) else "No matching test files found."

    head = ui.page_head(cid, "")
    file_bar = _file_head(cid, norm, language, f"{lines:,} {line_unit}", scanned=True)
    body = (
        f'{head}<div class="file-page">'
        f'{file_bar}'
        f'{_size_card(size_series, scanned=True)}'
        f'<div class="grid-2">'
        f'{_commits_card(commits, scanned=True)}'
        f'{_functions_card(functions, scanned=True)}'
        f'</div>'
        f'{_together_card(cid, together, code_paths, scanned=True)}'
        f'<div class="grid-2">'
        f'{_path_list_card("Imports", cid, imports_out, code_paths, "Does not import other files in this codebase.", scanned=True, height=200)}'
        f'{_path_list_card("Imported by", cid, imported_by, code_paths, "No other files import this file.", scanned=True, height=200)}'
        f'</div>'
        f'<div class="grid-2">'
        f'{_path_list_card("Tests for it", cid, tests, code_paths, tests_empty, scanned=True, height=200)}'
        f'{_duplicates_card(cid, norm, dup_lines, code_paths, scanned=True)}'
        f'</div>'
        f'</div>'
    )
    fname = ui.split_path(norm)[0] or norm
    return ui.shell(f"{fname} · {cb_name}", body, active_id=cid, extra_css=CSS)
