"""Risks screen frame (PAGES 9, R24)."""
from __future__ import annotations

import importlib
from pathlib import Path

from codestats import store, ui

_SECTIONS: tuple[tuple[str, str, str], ...] = (
    (
        "tangle",
        "Most tangled functions",
        "Long functions with many branches are the hardest to change safely.",
    ),
    (
        "together",
        "Files that change together",
        "Files that often change in the same commits tend to hide shared assumptions.",
    ),
    (
        "untested",
        "Busy files without tests",
        "Files that change often without matching tests are where regressions hide.",
    ),
    (
        "duplicates",
        "Repeated code",
        "Copied blocks mean a bug fixed in one place can stay broken in another.",
    ),
    (
        "secrets",
        "Things that look like secrets",
        "Keys, tokens, or huge files committed to git are hard to scrub later.",
    ),
    (
        "cycles",
        "Import loops",
        "Files that import each other in a circle make startup and refactoring fragile.",
    ),
)

CSS = """
.risks-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  min-width: 0;
}
.risks-grid > * {
  min-width: 0;
}
.risks-card .ct {
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
}
.risks-card .cs {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 100%;
}
@media (max-width: 760px) {
  .risks-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
"""


def _codebase_name(cid: str) -> str:
    core = store.load_scan(cid)
    if isinstance(core, dict) and core.get("name"):
        return str(core["name"])
    root = store.root_for(cid)
    return Path(root).name if root else cid


def _section(name: str, cid: str) -> tuple[str, str]:
    try:
        mod = importlib.import_module(f"codestats.pages.risk_sections.{name}")
        css = getattr(mod, "CSS", "") or ""
        html = mod.render(cid)
        if not isinstance(html, str):
            html = ""
        return html, css
    except Exception:
        return ui.empty("Could not draw this part.", 200), ""


def render(cid: str) -> str:
    """Render the fixed six-card Risks screen for a codebase."""
    cards_html: list[str] = []
    css_parts: list[str] = [CSS]

    for mod_name, title, subtitle in _SECTIONS:
        body, sec_css = _section(mod_name, cid)
        if sec_css:
            css_parts.append(sec_css)
        cards_html.append(ui.card(title, body, sub=ui.esc(subtitle), cls="risks-card", height=320))

    head = ui.page_head(cid, "risks")
    content = f'{head}<div class="risks-grid">{"".join(cards_html)}</div>'
    extra_css = "\n".join(css_parts)
    name = _codebase_name(cid)
    return ui.shell(f"{name} · Risks", content, active_id=cid, extra_css=extra_css)
