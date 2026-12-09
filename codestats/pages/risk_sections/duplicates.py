"""Risks section: Repeated code (PAGES 9, CONTRACTS 6.4, R12, R24, R25, W34)."""
from __future__ import annotations

from codestats import store, ui

CSS = """
.rdup-place {
  display: inline-flex;
  align-items: baseline;
  white-space: nowrap;
}
.rdup-line {
  font-family: var(--mono);
  font-size: 12px;
  color: var(--muted);
}
"""


def _fmt_place(cid: str, path: str, line: object, code_paths: frozenset[str]) -> str:
    link = ui.file_link(cid, path, linked=path in code_paths)
    try:
        ln = int(line) if line is not None else 0
    except (TypeError, ValueError):
        ln = 0
    if ln > 0:
        return f'<span class="rdup-place">{link}<span class="rdup-line">:{ln}</span></span>'
    return f'<span class="rdup-place">{link}</span>'


def render(cid: str) -> str:
    """Render the body of the Repeated code risks card."""
    data = store.load_analysis(cid, "duplicates")
    if data is None:
        if store.load_scan(cid) is None:
            return ui.empty("Not scanned yet.", 200)
        return ui.empty("Not measured.", 200)

    blocks = data.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        return ui.empty("No repeated blocks found.", 200)

    code_paths = store.code_paths(cid)
    rows: list[list[object]] = []
    for item in blocks:
        if not isinstance(item, (list, tuple)) or len(item) < 5:
            continue
        path_a = str(item[0] or "")
        line_a = item[1]
        path_b = str(item[2] or "")
        line_b = item[3]
        try:
            lines = int(item[4])
        except (TypeError, ValueError):
            lines = 0
        if not path_a or not path_b:
            continue
        rows.append([
            (f"{lines:,}", lines),
            _fmt_place(cid, path_a, line_a, code_paths),
            _fmt_place(cid, path_b, line_b, code_paths),
        ])

    if not rows:
        return ui.empty("No repeated blocks found.", 200)

    headers = [("Lines", "r"), ("Place A", ""), ("Place B", "")]
    return ui.table(headers, rows)
