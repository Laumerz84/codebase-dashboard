"""Codebase Folders page: /c/<cid>/folders?dir= (PAGES 7, R12, R23, R25, R26, R30, R53-R54).

Approved page details (R0b, feedback/W31.md):
- W31-8: Share column measures % of the current `dir`'s lines of code.
- W31-9: `charts_trend.stacked_bar` includes direct child folders plus "(files here)"
  when direct files in `dir` have > 0 lines of code (R23).
- W31-10: File rows show "–" for Files (data-v="" so missing stays at bottom on sort);
  non-git codebases show "–" for Changes 90 d; missing or 0-function tangle shows "–".
- W31-11: File rows show basename linking to /c/<cid>/file?path=<rel> (gated by
  store.code_paths per R12).
- W31-12: `dir` normalizes "\\" to "/" and strips leading/trailing slashes; unknown `dir`
  returns HTTP 200 with "No such folder in the last scan."; scanned root with 0 code
  files shows "No code files in the last scan.".
- W31-13: Never-scanned codebase renders the same fixed-height layout with
  "Not scanned yet.".
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from codestats import charts_trend, store, ui

CSS = (
    ".f-crumbs{display:flex;align-items:center;gap:6px;height:36px;padding:0 12px;"
    "background:var(--card);border:1px solid var(--line);border-radius:10px;"
    "overflow-x:auto;overflow-y:hidden;white-space:nowrap;scrollbar-width:thin;"
    "font-size:13px;min-width:0}"
    ".f-crumb{color:var(--accent);font-weight:500;flex:none}"
    ".f-crumb:hover{text-decoration:underline}"
    ".f-crumb-cur{color:var(--fg);font-weight:600}"
    ".f-sep{color:var(--muted);flex:none;user-select:none}"
    ".f-bar-card .card-body{overflow:hidden;justify-content:center}"
    ".f-table-card .card-body{overflow:hidden}"
    ".f-table-card .tbl-wrap{flex:1 1 auto;min-height:0;overflow:auto}"
    ".f-table-card thead th{position:sticky;top:0;background:var(--card);z-index:2}"
    ".f-table-card .empty-box,.f-bar-card .empty-box{flex:1 1 auto;padding:8px}"
    ".f-link{display:inline-flex;align-items:center;gap:7px;max-width:260px;"
    "min-width:0;vertical-align:middle}"
    ".f-link span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}"
    ".f-dir{color:var(--fg);font-weight:600}"
    ".f-dir .ic{color:var(--accent)}"
    ".f-dir:hover span{color:var(--accent);text-decoration:underline}"
    ".f-file{color:var(--accent);font-family:var(--mono);font-size:12.5px}"
    ".f-file .ic{color:var(--muted)}"
    ".f-file:hover span{text-decoration:underline}"
    ".f-file-plain{color:var(--fg)}"
    ".f-file-plain:hover span{text-decoration:none}"
    ".f-share{display:flex;align-items:center;gap:8px;min-width:110px}"
    ".f-share .bar-track{flex:1 1 auto;min-width:60px}"
    ".f-pct{width:34px;text-align:right;flex:none}"
    ".f-kind-dir{background:var(--accent-soft);color:var(--accent);font-weight:600}"
)

_TABLE_HEADERS: list[tuple[str, str]] = [
    ("Name", ""),
    ("Kind", ""),
    ("Files", "r"),
    ("Lines of code", "r"),
    ("Share", ""),
    ("Comments", "r"),
    ("Changes 90 d", "r"),
    ("Tangle", "r"),
    ("TODOs", "r"),
    ("Size", "r"),
]


def _normalize_dir(raw: str | None) -> str:
    cleaned = (raw or "").replace("\\", "/")
    parts = [p for p in cleaned.split("/") if p]
    return "/".join(parts)


def _codebase_name(cid: str, core: dict[str, Any] | None) -> str:
    if isinstance(core, dict) and core.get("name"):
        return str(core["name"])
    root = store.root_for(cid) or ""
    if root:
        return Path(root).name or root
    return cid


def _breadcrumbs(cid: str, cb_name: str, norm_dir: str) -> str:
    cid_q = quote(str(cid), safe="")
    root_href = f"/c/{cid_q}/folders"
    parts = norm_dir.split("/") if norm_dir else []

    root_cls = "f-crumb f-crumb-cur" if not parts else "f-crumb"
    root_aria = ' aria-current="page"' if not parts else ""
    items = [f'<a class="{root_cls}" href="{root_href}"{root_aria}>{ui.esc(cb_name)}</a>']

    acc: list[str] = []
    for idx, part in enumerate(parts):
        acc.append(part)
        sub_path = "/".join(acc)
        href = f"/c/{cid_q}/folders?dir={quote(sub_path, safe='/')}"
        is_last = idx == len(parts) - 1
        cls = "f-crumb f-crumb-cur" if is_last else "f-crumb"
        aria = ' aria-current="page"' if is_last else ""
        items.append('<span class="f-sep" aria-hidden="true">/</span>')
        items.append(f'<a class="{cls}" href="{href}"{aria}>{ui.esc(part)}</a>')

    return f'<nav class="f-crumbs" aria-label="Folder path">{"".join(items)}</nav>'


def _extract_tangle_scores(tangle_files: dict[str, Any], norm_dir: str) -> tuple[dict[str, int], dict[str, int]]:
    """Return (folder_max_scores, file_max_scores) for direct children of norm_dir."""
    folder_scores: dict[str, int] = {}
    file_scores: dict[str, int] = {}
    prefix = f"{norm_dir}/" if norm_dir else ""

    for fpath, stats in tangle_files.items():
        if not isinstance(fpath, str) or not isinstance(stats, (list, tuple)) or len(stats) < 3:
            continue
        try:
            score = int(stats[2])
        except (TypeError, ValueError):
            continue
        if score <= 0:
            continue

        if norm_dir:
            if not fpath.startswith(prefix):
                continue
            rem = fpath[len(prefix):]
            if not rem:
                continue
            if "/" in rem:
                child_path = prefix + rem.split("/", 1)[0]
                if score > folder_scores.get(child_path, 0):
                    folder_scores[child_path] = score
            else:
                file_scores[fpath] = score
        else:
            if "/" in fpath:
                child_path = fpath.split("/", 1)[0]
                if score > folder_scores.get(child_path, 0):
                    folder_scores[child_path] = score
            else:
                file_scores[fpath] = score

    return folder_scores, file_scores


def _dash_cell() -> tuple[str, None]:
    return ('<span class="muted">–</span>', None)


def _share_cell(code: int, total_code: int) -> tuple[str, float]:
    pct = (code / total_code * 100.0) if total_code > 0 else 0.0
    cell_html = f'<div class="f-share">{ui.bar(pct)}<span class="muted small f-pct">{pct:.0f}%</span></div>'
    return (cell_html, round(pct, 3))


def render(cid: str, dir: str = "") -> str:
    norm_dir = _normalize_dir(dir)
    core = store.load_scan(cid)
    cb_name = _codebase_name(cid, core)
    head = ui.page_head(cid, "folders")
    crumbs = _breadcrumbs(cid, cb_name, norm_dir)

    title = f"{cb_name} / {norm_dir} · Folders" if norm_dir else f"{cb_name} · Folders"

    if core is None:
        bar_card = ui.card(
            "Lines of code by folder",
            ui.empty("Not scanned yet."),
            cls="f-bar-card",
            height=112,
        )
        tbl_card = ui.card(
            "Contents",
            ui.empty("Not scanned yet."),
            cls="f-table-card",
            height=600,
        )
        content = f'{head}<div class="stack">{crumbs}{bar_card}{tbl_card}</div>'
        return ui.shell(title, content, active_id=cid, extra_css=CSS)

    folders_map = core.get("folders") if isinstance(core.get("folders"), dict) else {}
    files_list = core.get("files") if isinstance(core.get("files"), list) else []

    if norm_dir and norm_dir not in folders_map:
        msg = "No such folder in the last scan."
        bar_card = ui.card(
            "Lines of code by folder",
            ui.empty(msg),
            cls="f-bar-card",
            height=112,
        )
        tbl_card = ui.card(
            "Contents",
            ui.empty(msg),
            cls="f-table-card",
            height=600,
        )
        content = f'{head}<div class="stack">{crumbs}{bar_card}{tbl_card}</div>'
        return ui.shell(title, content, active_id=cid, extra_css=CSS)

    cur_folder = folders_map.get(norm_dir)
    if not isinstance(cur_folder, dict):
        cur_folder = {"files": 0, "code": 0, "comment": 0, "blank": 0, "bytes": 0, "todos": 0, "churn": 0}

    is_git = bool(core.get("is_git"))
    tangle_data = store.load_analysis(cid, "tangle") or {}
    tangle_files = tangle_data.get("files") if isinstance(tangle_data.get("files"), dict) else {}
    folder_tangle, file_tangle = _extract_tangle_scores(tangle_files, norm_dir)
    code_paths = store.code_paths(cid)

    prefix = f"{norm_dir}/" if norm_dir else ""
    child_folders: list[tuple[str, str, dict[str, Any]]] = []
    for fpath, fdata in folders_map.items():
        if not isinstance(fpath, str) or not fpath or not isinstance(fdata, dict):
            continue
        if norm_dir:
            if not fpath.startswith(prefix):
                continue
            rem = fpath[len(prefix):]
            if not rem or "/" in rem:
                continue
            child_name = rem
        else:
            if "/" in fpath:
                continue
            child_name = fpath
        child_folders.append((child_name, fpath, fdata))

    direct_files: list[tuple[str, str, list[Any]]] = []
    for row in files_list:
        if not isinstance(row, (list, tuple)) or len(row) < 8:
            continue
        fpath = str(row[0] or "")
        parent, _, fname = fpath.rpartition("/")
        if parent == norm_dir and fname:
            direct_files.append((fname, fpath, list(row)))

    child_folders.sort(key=lambda item: (-int(item[2].get("code", 0) or 0), item[0].lower(), item[0]))
    direct_files.sort(key=lambda item: (-int(item[2][2] or 0), item[0].lower(), item[0]))

    dir_code = int(cur_folder.get("code", 0) or 0)
    dir_files = int(cur_folder.get("files", 0) or 0)

    bar_parts: list[tuple[str, int]] = []
    for child_name, _cpath, fdata in child_folders:
        c_code = int(fdata.get("code", 0) or 0)
        if c_code > 0:
            bar_parts.append((child_name, c_code))
    direct_code = sum(int(item[2][2] or 0) for item in direct_files)
    if direct_code > 0:
        bar_parts.append(("(files here)", direct_code))

    bar_sub = f"{ui.compact(dir_code)} lines · {dir_files:,} {'file' if dir_files == 1 else 'files'}"
    bar_card = ui.card(
        "Lines of code by folder",
        charts_trend.stacked_bar(bar_parts, height=18),
        sub=ui.esc(bar_sub),
        cls="f-bar-card",
        height=112,
    )

    cid_q = quote(str(cid), safe="")
    table_rows: list[list[Any]] = []

    for child_name, cpath, fdata in child_folders:
        f_count = int(fdata.get("files", 0) or 0)
        code = int(fdata.get("code", 0) or 0)
        comment = int(fdata.get("comment", 0) or 0)
        nbytes = int(fdata.get("bytes", 0) or 0)
        todos = int(fdata.get("todos", 0) or 0)
        churn = int(fdata.get("churn", 0) or 0)
        t_score = folder_tangle.get(cpath)

        href = f"/c/{cid_q}/folders?dir={quote(cpath, safe='/')}"
        name_html = (
            f'<a class="f-link f-dir" href="{href}" title="{ui.esc(cpath)}">'
            f'{ui.icon("folder", 14)}<span>{ui.esc(child_name)}</span></a>'
        )
        kind_html = '<span class="lang f-kind-dir">folder</span>'
        changes_cell: tuple[str, int | None] = (f"{churn:,}", churn) if is_git else _dash_cell()
        tangle_cell: tuple[str, int | None] = (f"{t_score:,}", t_score) if t_score is not None else _dash_cell()

        table_rows.append([
            (name_html, child_name),
            (kind_html, "folder"),
            (f"{f_count:,}", f_count),
            (f"{code:,}", code),
            _share_cell(code, dir_code),
            (f"{comment:,}", comment),
            changes_cell,
            tangle_cell,
            (f"{todos:,}", todos),
            (ui.fmt_bytes(nbytes), nbytes),
        ])

    for fname, fpath, row in direct_files:
        lang = str(row[1] or "")
        code = int(row[2] or 0)
        comment = int(row[3] or 0)
        nbytes = int(row[5] or 0)
        c90 = int(row[6] or 0)
        todos = int(row[7] or 0)
        t_score = file_tangle.get(fpath)

        if fpath in code_paths:
            href = f"/c/{cid_q}/file?path={quote(fpath, safe='')}"
            name_html = (
                f'<a class="f-link f-file" href="{href}" title="{ui.esc(fpath)}">'
                f'{ui.icon("file", 14)}<span>{ui.esc(fname)}</span></a>'
            )
        else:
            name_html = (
                f'<span class="f-link f-file f-file-plain" title="{ui.esc(fpath)}">'
                f'{ui.icon("file", 14)}<span>{ui.esc(fname)}</span></span>'
            )
        kind_html = f'<span class="lang">{ui.esc(lang)}</span>'
        changes_cell = (f"{c90:,}", c90) if is_git else _dash_cell()
        tangle_cell = (f"{t_score:,}", t_score) if t_score is not None else _dash_cell()

        table_rows.append([
            (name_html, fname),
            (kind_html, lang),
            _dash_cell(),
            (f"{code:,}", code),
            _share_cell(code, dir_code),
            (f"{comment:,}", comment),
            changes_cell,
            tangle_cell,
            (f"{todos:,}", todos),
            (ui.fmt_bytes(nbytes), nbytes),
        ])

    n_dirs = len(child_folders)
    n_files_here = len(direct_files)
    sub_parts = []
    if n_dirs:
        sub_parts.append(f"{n_dirs:,} {'folder' if n_dirs == 1 else 'folders'}")
    if n_files_here:
        sub_parts.append(f"{n_files_here:,} {'file' if n_files_here == 1 else 'files'}")
    tbl_sub = " · ".join(sub_parts)

    if table_rows:
        tbl_body = ui.table(
            _TABLE_HEADERS,
            table_rows,
            table_id="folders-table",
            sortable=True,
        )
    else:
        tbl_body = ui.empty("No code files in the last scan.")

    tbl_card = ui.card(
        "Contents",
        tbl_body,
        sub=ui.esc(tbl_sub),
        cls="f-table-card",
        height=600,
    )

    content = f'{head}<div class="stack">{crumbs}{bar_card}{tbl_card}</div>'
    return ui.shell(title, content, active_id=cid, extra_css=CSS)
