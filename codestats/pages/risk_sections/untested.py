"""Risks section: Busy files without tests (PAGES 9, CONTRACTS 6.7, R12, R24, R25, W33)."""
from __future__ import annotations

from codestats import store, ui

CSS = ""

_EMPTY_HEIGHT = 200


def render(cid: str) -> str:
    """Render inner HTML for the Busy files without tests card."""
    core = store.load_scan(cid)
    if core is None:
        return ui.empty("Not scanned yet.", _EMPTY_HEIGHT)

    data = store.load_analysis(cid, "untested")
    if data is None:
        return ui.empty("Not measured yet.", _EMPTY_HEIGHT)

    raw_hot = data.get("untested_hot")
    if not isinstance(raw_hot, list) or not raw_hot:
        return ui.empty("No busy files are missing tests.", _EMPTY_HEIGHT)

    is_git = bool(core.get("is_git"))
    code_paths = store.code_paths(cid)
    rows: list[list[str]] = []
    for item in raw_hot:
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        path = str(item[0] or "")
        try:
            lines_text = f"{int(item[1]):,}"
        except (TypeError, ValueError):
            lines_text = "–"
        if not is_git:
            changes_text = "–"
        else:
            try:
                changes_text = f"{int(item[2]):,}"
            except (TypeError, ValueError):
                changes_text = "–"

        rows.append([
            ui.file_link(cid, path, linked=path in code_paths),
            lines_text,
            changes_text,
        ])

    if not rows:
        return ui.empty("No busy files are missing tests.", _EMPTY_HEIGHT)

    headers = [
        ("File", ""),
        ("Lines", "r"),
        ("Changes 90 d", "r"),
    ]
    return ui.table(headers, rows, sortable=False)
