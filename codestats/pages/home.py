"""Home screen frame (PAGES 3, R4, R20, R21, R24)."""
from __future__ import annotations

import importlib

from codestats import store, ui

CSS = """
.home-stack {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.home-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 40px;
  flex-wrap: wrap;
}
.home-title {
  display: flex;
  align-items: baseline;
  gap: 10px;
  min-width: 0;
}
.home-title h1 {
  margin: 0;
  font-size: 20px;
  line-height: 28px;
  font-weight: 600;
}
.home-count {
  color: var(--muted);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.home-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1 1 auto;
  justify-content: flex-end;
  min-width: 0;
  flex-wrap: wrap;
}
.home-add {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 0 1 320px;
  min-width: 0;
}
.home-add input {
  flex: 1 1 auto;
  min-width: 0;
  height: 32px;
  padding: 0 10px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--card);
  color: var(--fg);
  font: inherit;
  font-size: 13px;
  box-sizing: border-box;
}
.home-add button {
  height: 32px;
  padding: 0 12px;
  white-space: nowrap;
  flex: 0 0 auto;
}
.home-head .status {
  flex: 0 0 200px;
  width: 200px;
  min-width: 200px;
  max-width: 200px;
  height: 32px;
  line-height: 32px;
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.home-err {
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--red-bg);
  color: var(--red);
  border: 1px solid var(--line);
  font-size: 13px;
  line-height: 20px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.home-tiles {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 12px;
  height: 96px;
}
.home-tiles > * {
  min-width: 0;
  height: 100%;
  box-sizing: border-box;
  overflow: hidden;
}
.home-tiles > :only-child {
  grid-column: 1 / -1;
}
.home-split {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 12px;
  align-items: stretch;
}
.home-right {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.home-lobbies {
  padding: 10px 14px;
}
.home-lobbies-link {
  color: var(--accent);
  text-decoration: none;
  font-size: 12px;
  white-space: nowrap;
}
.home-lobbies-link:hover {
  text-decoration: underline;
}
@media (max-width: 760px) {
  .home-head {
    align-items: stretch;
  }
  .home-actions {
    width: 100%;
    justify-content: space-between;
  }
  .home-add {
    flex: 1 1 100%;
  }
  .home-head .status {
    flex: 1 1 0;
    width: auto;
    min-width: 0;
    max-width: none;
    text-align: left;
  }
  .home-tiles {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    height: auto;
    grid-auto-rows: 96px;
  }
  .home-tiles > :only-child {
    height: auto;
    min-height: 96px;
  }
  .home-split {
    grid-template-columns: minmax(0, 1fr);
  }
}
"""


def _section(name: str, cards: list[dict], since_ts: float, fallback_height: int) -> tuple[str, str]:
    try:
        mod = importlib.import_module(f"codestats.pages.home_sections.{name}")
        css = getattr(mod, "CSS", "") or ""
        html = mod.render(cards, since_ts)
        if not isinstance(html, str):
            html = ""
        return html, css
    except Exception:
        return ui.empty("Could not draw this part.", fallback_height), ""


def render(error: str = "") -> str:
    """Render the fixed-layout Home dashboard."""
    since_ts = store.visit()
    cards = store.load_cards()
    n = len(cards)
    count_label = f"{n} codebase" if n == 1 else f"{n} codebases"

    tiles_html, tiles_css = _section("tiles", cards, since_ts, 96)
    agents_html, agents_css = _section("agents", cards, since_ts, 240)
    loose_html, loose_css = _section("loose", cards, since_ts, 130)
    lobbies_html, lobbies_css = _section("lobbies", cards, since_ts, 52)
    rediscover_html, rediscover_css = _section("rediscover", cards, since_ts, 140)
    calendar_html, calendar_css = _section("calendar", cards, since_ts, 100)
    table_html, table_css = _section("table", cards, since_ts, 540)

    extra_css = "\n".join(
        part
        for part in (
            CSS,
            tiles_css,
            agents_css,
            loose_css,
            lobbies_css,
            rediscover_css,
            calendar_css,
            table_css,
        )
        if part
    )

    err_html = f'<div class="home-err">{ui.esc(error)}</div>' if error else ""

    head_html = (
        '<div class="home-head">'
        '<div class="home-title">'
        "<h1>Home</h1>"
        f'<span class="home-count">{ui.esc(count_label)}</span>'
        "</div>"
        '<div class="home-actions">'
        '<form class="home-add" action="/scan" method="get">'
        '<input type="text" name="path" placeholder="Add a folder, e.g. C:\\code\\my-project" aria-label="Add a folder">'
        '<button type="submit" class="btn">Add</button>'
        "</form>"
        '<div class="status" data-status="all"></div>'
        '<button type="button" class="btn" data-rescan="all">Rescan all</button>'
        "</div>"
        "</div>"
    )

    tiles_row = f'<div class="home-tiles">{tiles_html}</div>'
    agents_card = ui.card("Agents", agents_html, cls="home-agents", height=340)
    loose_card = ui.card("Loose ends", loose_html, cls="home-loose", height=220)
    lobbies_card = ui.card(
        "Lobbies",
        lobbies_html,
        sub='<a class="home-lobbies-link" href="/lobbies">All lobbies</a>',
        cls="home-lobbies",
        height=108,
    )
    split_row = (
        '<div class="home-split">'
        f"{agents_card}"
        f'<div class="home-right">{loose_card}{lobbies_card}</div>'
        "</div>"
    )
    rediscover_card = ui.card("Rediscover", rediscover_html, cls="home-rediscover", height=230)
    calendar_card = ui.card("Your year in code", calendar_html, cls="home-calendar", height=190)
    table_card = ui.card("All codebases", table_html, cls="home-table", height=640)

    content = (
        '<div class="home-stack">'
        f"{head_html}"
        f"{err_html}"
        f"{tiles_row}"
        f"{split_row}"
        f"{rediscover_card}"
        f"{calendar_card}"
        f"{table_card}"
        "</div>"
    )

    return ui.shell("Home", content, active_id="home", extra_css=extra_css)
