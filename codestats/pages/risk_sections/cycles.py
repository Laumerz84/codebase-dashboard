"""Risks section: Import loops (PAGES 9, CONTRACTS 6.5, R12, R24, R25, W34)."""
from __future__ import annotations

from codestats import store, ui

CSS = """
.rcyc-sep {
  color: var(--muted);
  padding: 0 2px;
}
"""


def render(cid: str) -> str:
    """Render the body of the Import loops risks card."""
    data = store.load_analysis(cid, "imports")
    if data is None:
        if store.load_scan(cid) is None:
            return ui.empty("Not scanned yet.", 200)
        return ui.empty("Not measured.", 200)

    cycles = data.get("cycles")
    if not isinstance(cycles, list) or not cycles:
        return ui.empty("No import loops found.", 200)

    code_paths = store.code_paths(cid)
    rows: list[list[object]] = []
    for group in cycles:
        if not isinstance(group, (list, tuple)):
            continue
        files = [str(p) for p in group if isinstance(p, str) and p]
        if len(files) < 2:
            continue
        links = [ui.file_link(cid, p, linked=p in code_paths) for p in files]
        loop_html = '<span class="rcyc-sep"> → </span>'.join(links)
        rows.append([(f"{len(files):,}", len(files)), loop_html])

    if not rows:
        return ui.empty("No import loops found.", 200)

    headers = [("Files", "r"), ("Loop", "")]
    return ui.table(headers, rows)
