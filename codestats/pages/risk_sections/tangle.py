"""Risks section: Most tangled functions (PAGES 9, CONTRACTS 6.2, R12, R24, R25, W33)."""
from __future__ import annotations

from codestats import store, ui

CSS = """
.tangle-fn {
  display: inline-block;
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
  font-size: 12.5px;
}
.tangle-score {
  font-weight: 600;
}
.tangle-high {
  color: var(--red);
}
.tangle-est {
  margin-left: 4px;
  font-weight: 500;
}
"""

_EMPTY_HEIGHT = 200


def render(cid: str) -> str:
    """Render inner HTML for the Most tangled functions card."""
    core = store.load_scan(cid)
    if core is None:
        return ui.empty("Not scanned yet.", _EMPTY_HEIGHT)

    data = store.load_analysis(cid, "tangle")
    if data is None:
        return ui.empty("Not measured yet.", _EMPTY_HEIGHT)

    raw_functions = data.get("functions")
    if not isinstance(raw_functions, list) or not raw_functions:
        return ui.empty("No tangled functions found.", _EMPTY_HEIGHT)

    code_paths = store.code_paths(cid)
    rows: list[list[str]] = []
    for item in raw_functions:
        if not isinstance(item, (list, tuple)) or len(item) < 6:
            continue
        path = str(item[0] or "")
        name = str(item[1] or "")
        try:
            line = int(item[2])
        except (TypeError, ValueError):
            line = 0
        try:
            length_text = f"{int(item[3]):,}"
        except (TypeError, ValueError):
            length_text = "–"
        try:
            score = int(item[4])
            score_text = f"{score:,}"
            score_cls = "tangle-score tangle-high" if score > 10 else "tangle-score"
        except (TypeError, ValueError):
            score_text = "–"
            score_cls = "tangle-score"
        exact = bool(item[5])

        tip = f"{name} (line {line})" if line > 0 else name
        fn_html = f'<span class="tangle-fn mono" title="{ui.esc(tip)}">{ui.esc(name)}</span>'
        file_html = ui.file_link(cid, path, linked=path in code_paths)
        est_html = (
            ' <span class="tag tangle-est" title="Estimated from braces and keywords">estimated</span>'
            if not exact
            else ""
        )
        tangle_html = f'<span class="{score_cls}">{score_text}</span>{est_html}'
        rows.append([fn_html, file_html, length_text, tangle_html])

    if not rows:
        return ui.empty("No tangled functions found.", _EMPTY_HEIGHT)

    headers = [
        ("Function", ""),
        ("File", ""),
        ("Lines", "r"),
        ("Tangle", "r"),
    ]
    return ui.table(headers, rows, sortable=False)
