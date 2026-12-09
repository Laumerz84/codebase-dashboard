"""Risks section: Files that change together (PAGES 9, CONTRACTS 6.3, R12, R24, R25, W33)."""
from __future__ import annotations

from codestats import store, ui

CSS = ""

_EMPTY_HEIGHT = 200


def render(cid: str) -> str:
    """Render inner HTML for the Files that change together card."""
    core = store.load_scan(cid)
    if core is None:
        return ui.empty("Not scanned yet.", _EMPTY_HEIGHT)

    if not core.get("is_git"):
        return ui.empty("Needs a git history.", _EMPTY_HEIGHT)

    data = store.load_analysis(cid, "coupling")
    if data is None:
        return ui.empty("Not measured yet.", _EMPTY_HEIGHT)

    raw_pairs = data.get("pairs")
    if not isinstance(raw_pairs, list) or not raw_pairs:
        return ui.empty("No files change together often.", _EMPTY_HEIGHT)

    code_paths = store.code_paths(cid)
    rows: list[list[str]] = []
    for item in raw_pairs:
        if not isinstance(item, (list, tuple)) or len(item) < 4:
            continue
        path_a = str(item[0] or "")
        path_b = str(item[1] or "")
        try:
            times_text = f"{int(item[2]):,}"
        except (TypeError, ValueError):
            times_text = "–"
        try:
            pct_text = f"{round(float(item[3]) * 100)}%"
        except (TypeError, ValueError):
            pct_text = "–"

        rows.append([
            ui.file_link(cid, path_a, linked=path_a in code_paths),
            ui.file_link(cid, path_b, linked=path_b in code_paths),
            times_text,
            pct_text,
        ])

    if not rows:
        return ui.empty("No files change together often.", _EMPTY_HEIGHT)

    headers = [
        ("File A", ""),
        ("File B", ""),
        ("Times together", "r"),
        ("How often", "r"),
    ]
    return ui.table(headers, rows, sortable=False)
