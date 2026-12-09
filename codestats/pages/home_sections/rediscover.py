"""Home screen Rediscover section (PAGES 3.4, R4, R12, R24, W26-10..W26-15).

Approved rules (R0b, R4, R12, R24, R53-R54):
- Three fixed columns inside the 230 px Rediscover card drawn by pages/home.py.
- "Been a while": oldest 4 non-missing codebases with last_ts >= 30 days ago
  (tie-break by name, then cid). Shows "Nothing untouched for 30+ days." when 0 match,
  and pads with blank slots to 4 rows when 1-3 match.
- "Remember this?": deterministic daily pick (local YYYY-MM-DD) across all features and
  reusable_parts from saved "about" briefings of recent codebases. "Open" links to
  /c/<cid>/file?path=<where> only when `where` exactly matches a path in store.code_paths(cid),
  else /c/<cid>; `where` is omitted on feature items. Fallback button for the largest scanned
  codebase is hidden when settings["briefs"] == "off", when no scanned codebase exists, or when
  briefings already exist with empty features/reusable_parts.
- "Find something you built": GET /search form, "Parts bin (<n>)" counting
  reusable_parts + features across all saved briefings, and "Shared code (<n> blocks)"
  from store.load_global("shared").
"""
from __future__ import annotations

import hashlib
import time
from datetime import date
from typing import Any
from urllib.parse import quote

from codestats import brief, settings, store, ui

STALE_SECONDS = 30 * 86400
STALE_SLOTS = 4

CSS = """
.rd-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  min-width: 0;
  flex: 1 1 auto;
}
.rd-col {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}
.rd-col + .rd-col {
  border-left: 1px solid var(--line);
  padding-left: 16px;
}
.rd-head {
  font-size: 11.5px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--muted);
  height: 18px;
  line-height: 18px;
  margin-bottom: 8px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  flex: none;
}
.rd-stale-list {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.rd-stale-row {
  display: flex;
  flex-direction: column;
  justify-content: center;
  height: 34px;
  padding: 2px 6px;
  margin: 0 -6px;
  border-radius: 7px;
  min-width: 0;
  flex: none;
}
a.rd-stale-row:hover {
  background: var(--soft);
}
.rd-stale-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
  line-height: 16px;
}
.rd-stale-name {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--fg);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.rd-stale-age {
  font-size: 11px;
  white-space: nowrap;
  flex: none;
  font-variant-numeric: tabular-nums;
}
.rd-stale-desc {
  font-size: 11.5px;
  line-height: 14px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.rd-slot-blank {
  user-select: none;
  pointer-events: none;
}
.rd-empty-col {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 10px;
  min-height: 116px;
  font-size: 12.5px;
  color: var(--muted);
  min-width: 0;
}
.rd-empty-col p {
  margin: 0;
  line-height: 1.45;
}
.rd-rem-body {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
}
.rd-rem-name {
  font-size: 13.5px;
  font-weight: 600;
  line-height: 20px;
  height: 20px;
  color: var(--fg);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rd-rem-what {
  font-size: 12px;
  line-height: 17px;
  height: 34px;
  margin-top: 4px;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}
.rd-rem-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 20px;
  line-height: 20px;
  margin-top: 6px;
  font-size: 12px;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
}
.rd-rem-cb {
  font-weight: 600;
  color: var(--fg);
  flex: 0 1 auto;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rd-rem-cb:hover {
  color: var(--accent);
}
.rd-rem-meta .flink {
  font-size: 11.5px;
  flex: 0 1 auto;
  min-width: 0;
}
.rd-rem-actions {
  margin-top: auto;
  padding-top: 8px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.rd-search {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  margin-bottom: 10px;
}
.rd-search input {
  flex: 1 1 auto;
  min-width: 0;
  width: 0;
  height: 30px;
  padding: 0 9px;
  font-size: 12.5px;
  border-radius: 8px;
}
.rd-search button {
  height: 30px;
  padding: 0 10px;
  flex: none;
}
.rd-links {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.rd-link {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 32px;
  padding: 0 10px;
  border-radius: 8px;
  background: var(--soft);
  border: 1px solid var(--line);
  font-size: 12.5px;
  font-weight: 500;
  color: var(--fg);
  min-width: 0;
}
.rd-link:hover {
  border-color: var(--accent);
  color: var(--accent);
}
.rd-link-text {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.rd-link .rd-arrow {
  color: var(--muted);
  flex: none;
}
@media (max-width: 760px) {
  .rd-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 12px;
  }
  .rd-col + .rd-col {
    border-left: 0;
    border-top: 1px solid var(--line);
    padding-left: 0;
    padding-top: 12px;
  }
  .rd-empty-col {
    min-height: 0;
    padding: 6px 0;
  }
}
"""


def _render_been_a_while(cards: list[dict[str, Any]], now: float) -> str:
    cutoff = now - STALE_SECONDS
    stale: list[dict[str, Any]] = []
    for c in cards:
        if not isinstance(c, dict) or c.get("missing"):
            continue
        cid = str(c.get("cid") or "")
        last_ts = c.get("last_ts")
        if not cid or not isinstance(last_ts, (int, float)):
            continue
        ts = float(last_ts)
        if ts > 0 and ts <= cutoff:
            stale.append(c)

    stale.sort(key=lambda c: (float(c["last_ts"]), (c.get("name") or "").lower(), str(c.get("cid") or "")))
    picked = stale[:STALE_SLOTS]

    if not picked:
        body = '<div class="rd-empty-col"><p>Nothing untouched for 30+ days.</p></div>'
    else:
        rows: list[str] = []
        for c in picked:
            cid = str(c.get("cid") or "")
            name = str(c.get("name") or cid)
            age = ui.rel_time(c.get("last_ts"))
            one_liner = str(c.get("one_liner") or "").strip()
            desc_html = ui.esc(one_liner) if one_liner else "–"
            desc_title = ui.esc(one_liner) if one_liner else ""
            href = f"/c/{quote(cid, safe='')}"
            rows.append(
                f'<a class="rd-stale-row" href="{href}">'
                f'<div class="rd-stale-top">'
                f'<span class="rd-stale-name" title="{ui.esc(name)}">{ui.esc(name)}</span>'
                f'<span class="rd-stale-age muted">last touched {ui.esc(age)}</span>'
                f"</div>"
                f'<div class="rd-stale-desc muted" title="{desc_title}">{desc_html}</div>'
                f"</a>"
            )
        for _ in range(STALE_SLOTS - len(picked)):
            rows.append('<div class="rd-stale-row rd-slot-blank" aria-hidden="true">&nbsp;</div>')
        body = f'<div class="rd-stale-list">{"".join(rows)}</div>'

    return f'<div class="rd-col"><div class="rd-head">Been a while</div>{body}</div>'


def _collect_brief_items(cards: list[dict[str, Any]]) -> tuple[list[dict[str, str]], bool]:
    """Gather all features and reusable_parts from saved 'about' briefings for recent cards."""
    items: list[dict[str, str]] = []
    has_any_briefing = False
    seen_cids: set[str] = set()

    for c in cards:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("cid") or "")
        if not cid or cid in seen_cids:
            continue
        seen_cids.add(cid)
        cb_name = str(c.get("name") or cid)

        try:
            loaded = brief.load(cid)
        except Exception:
            loaded = None
        if not isinstance(loaded, dict):
            continue
        about_entry = loaded.get("about")
        if not isinstance(about_entry, dict):
            continue
        data = about_entry.get("data")
        if not isinstance(data, dict):
            continue
        has_any_briefing = True

        for feat in data.get("features") or ():
            if not isinstance(feat, dict):
                continue
            fname = str(feat.get("name") or "").strip()
            if not fname:
                continue
            items.append({
                "kind": "feature",
                "cid": cid,
                "cb_name": cb_name,
                "name": fname,
                "what": str(feat.get("what") or "").strip(),
                "where": "",
            })

        for part in data.get("reusable_parts") or ():
            if not isinstance(part, dict):
                continue
            pname = str(part.get("name") or "").strip()
            if not pname:
                continue
            items.append({
                "kind": "part",
                "cid": cid,
                "cb_name": cb_name,
                "name": pname,
                "what": str(part.get("what") or "").strip(),
                "where": str(part.get("where") or "").strip(),
            })

    items.sort(key=lambda it: (it["cid"], it["kind"], it["name"].lower(), it["where"]))
    return items, has_any_briefing


def _largest_scanned_card(cards: list[dict[str, Any]]) -> dict[str, Any] | None:
    scanned = [
        c for c in cards
        if isinstance(c, dict)
        and c.get("cid")
        and not c.get("missing")
        and c.get("scanned_ts") is not None
    ]
    if not scanned:
        return None
    scanned.sort(
        key=lambda c: (
            -int(c.get("loc") or 0),
            (c.get("name") or "").lower(),
            str(c.get("cid") or ""),
        )
    )
    return scanned[0]


def _render_remember_this(
    cards: list[dict[str, Any]],
    items: list[dict[str, str]],
    has_any_briefing: bool,
) -> str:
    if items:
        today_key = date.today().isoformat()
        digest = hashlib.sha256(today_key.encode("ascii")).digest()
        idx = int.from_bytes(digest[:4], "big") % len(items)
        item = items[idx]
        cid = item["cid"]
        cb_name = item["cb_name"]
        cb_href = f"/c/{quote(cid, safe='')}"
        where = item["where"].replace("\\", "/").strip() if item["kind"] == "part" else ""

        is_code_file = False
        if where:
            try:
                is_code_file = where in store.code_paths(cid)
            except Exception:
                is_code_file = False

        open_href = f"{cb_href}/file?path={quote(where, safe='')}" if is_code_file else cb_href

        where_html = ""
        if where:
            where_html = f'<span class="muted">·</span>{ui.file_link(cid, where, linked=is_code_file)}'

        what_text = item["what"] or "–"
        body = (
            '<div class="rd-rem-body">'
            f'<div class="rd-rem-name" title="{ui.esc(item["name"])}">{ui.esc(item["name"])}</div>'
            f'<div class="rd-rem-what muted" title="{ui.esc(what_text)}">{ui.esc(what_text)}</div>'
            f'<div class="rd-rem-meta">'
            f'<a class="rd-rem-cb" href="{cb_href}" title="{ui.esc(cb_name)}">{ui.esc(cb_name)}</a>'
            f"{where_html}"
            f"</div>"
            f'<div class="rd-rem-actions">'
            f'<a class="btn sm" href="{open_href}">Open</a>'
            f"</div>"
            f"</div>"
        )
    else:
        try:
            briefs_mode = str(settings.load().get("briefs") or "auto")
        except Exception:
            briefs_mode = "auto"

        btn_html = ""
        if briefs_mode != "off" and not has_any_briefing:
            largest = _largest_scanned_card(cards)
            if largest is not None:
                l_cid = str(largest["cid"])
                l_name = str(largest.get("name") or l_cid)
                btn_html = (
                    f'<div><button type="button" class="btn sm" data-brief="about" '
                    f'data-id="{ui.esc(l_cid)}" title="Write a briefing for {ui.esc(l_name)}">'
                    f"Brief {ui.esc(l_name)}</button></div>"
                )
        body = (
            '<div class="rd-empty-col">'
            "<p>Briefings will fill this in after the next overnight scan.</p>"
            f"{btn_html}"
            "</div>"
        )

    return f'<div class="rd-col"><div class="rd-head">Remember this?</div>{body}</div>'


def _render_find_something(parts_count: int) -> str:
    try:
        shared_doc = store.load_global("shared")
    except Exception:
        shared_doc = None
    blocks = shared_doc.get("blocks") if isinstance(shared_doc, dict) else None
    n_blocks = len(blocks) if isinstance(blocks, list) else 0
    blocks_word = "block" if n_blocks == 1 else "blocks"

    return (
        '<div class="rd-col">'
        '<div class="rd-head">Find something you built</div>'
        '<form class="rd-search" action="/search" method="get">'
        '<input type="search" name="q" placeholder="Search all codebases…" aria-label="Search all codebases">'
        '<button type="submit" class="btn sm">Search</button>'
        "</form>"
        '<div class="rd-links">'
        f'<a class="rd-link" href="/parts">'
        f'{ui.icon("parts", 14)}'
        f'<span class="rd-link-text">Parts bin ({parts_count:,})</span>'
        f'<span class="rd-arrow">{ui.icon("arrow-right", 13)}</span>'
        f"</a>"
        f'<a class="rd-link" href="/shared">'
        f'{ui.icon("shared", 14)}'
        f'<span class="rd-link-text">Shared code ({n_blocks:,} {blocks_word})</span>'
        f'<span class="rd-arrow">{ui.icon("arrow-right", 13)}</span>'
        f"</a>"
        "</div>"
        "</div>"
    )


def render(cards: list[dict[str, Any]], since_ts: float) -> str:
    """Render the Rediscover section body (three fixed columns)."""
    del since_ts
    safe_cards = list(cards) if isinstance(cards, list) else []
    now = time.time()
    items, has_any_briefing = _collect_brief_items(safe_cards)

    col_stale = _render_been_a_while(safe_cards, now)
    col_remember = _render_remember_this(safe_cards, items, has_any_briefing)
    col_find = _render_find_something(len(items))
    return f'<div class="rd-grid">{col_stale}{col_remember}{col_find}</div>'
