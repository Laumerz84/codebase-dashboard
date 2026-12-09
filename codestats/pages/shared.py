"""Shared code page (/shared): repeated code blocks across codebases (PAGES 16).

Approved rules (R0b, R12, R25, R28, W41-11):
- Reads cache/_global/shared.json via store.load_global("shared").
- Skips places whose cid is no longer in recent.json and omits any block with fewer
  than 2 remaining distinct codebases so no dead 404 links appear (R28, W41-11).
- Links each file via ui.file_link(cid, path, linked=path in store.code_paths(cid)) (R12).
- Blocks are shown longest first; places inside each block are ordered by codebase name,
  then file path, then line number.
"""
from __future__ import annotations

from urllib.parse import quote

from codestats import store, ui

CSS = """
.shared-head .actions { max-width: 100%; }
.sh-lines {
  display: inline-block;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.sh-places {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.sh-place {
  display: flex;
  align-items: baseline;
  gap: 6px;
  white-space: nowrap;
  min-width: 0;
}
.sh-cb {
  display: inline-block;
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--accent);
  font-weight: 600;
  vertical-align: bottom;
}
.sh-cb:hover { text-decoration: underline; }
.sh-ln {
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  flex: none;
}
#shared-table td {
  vertical-align: top;
}
@media (max-width: 760px) {
  .shared-head .filter-input { width: 100%; }
}
"""


def _count_label(n: int, singular: str, plural: str) -> str:
    return f"1 {singular}" if n == 1 else f"{n:,} {plural}"


def render() -> str:
    cards = store.load_cards()
    cb_names: dict[str, str] = {}
    for card in cards:
        if isinstance(card, dict) and card.get("cid"):
            cid = str(card["cid"])
            cb_names[cid] = str(card.get("name") or cid)

    doc = store.load_global("shared")
    raw_blocks = doc.get("blocks") if isinstance(doc, dict) and isinstance(doc.get("blocks"), list) else []
    updated_at = doc.get("at") if isinstance(doc, dict) else None

    # Filter out forgotten cids and keep blocks present in at least 2 active codebases (R28, W41-11).
    clean_blocks: list[tuple[int, list[tuple[str, str, str, int]]]] = []
    for blk in raw_blocks:
        if not isinstance(blk, dict):
            continue
        try:
            lines = int(blk.get("lines") or 0)
        except (TypeError, ValueError):
            continue
        if lines <= 0:
            continue
        raw_where = blk.get("where")
        if not isinstance(raw_where, list):
            continue
        places: list[tuple[str, str, str, int]] = []
        distinct_cids: set[str] = set()
        for entry in raw_where:
            if not isinstance(entry, (list, tuple)) or len(entry) < 3:
                continue
            cid = str(entry[0] or "")
            if cid not in cb_names:
                continue
            path = str(entry[1] or "").replace("\\", "/")
            try:
                line_no = int(entry[2])
            except (TypeError, ValueError):
                line_no = 0
            places.append((cb_names[cid], cid, path, line_no))
            distinct_cids.add(cid)
        if len(distinct_cids) < 2:
            continue
        places.sort(key=lambda p: (p[0].lower(), p[2].lower(), p[3], p[1]))
        clean_blocks.append((lines, places))

    # Longest blocks first (PAGES 16).
    clean_blocks.sort(
        key=lambda b: (
            -b[0],
            -len(b[1]),
            b[1][0][0].lower(),
            b[1][0][2].lower(),
            b[1][0][3],
        )
    )

    code_paths_cache: dict[str, frozenset[str]] = {}
    rows = []
    for lines, places in clean_blocks:
        place_htmls: list[str] = []
        sort_text_parts: list[str] = []
        for cb_name, cid, path, line_no in places:
            if cid not in code_paths_cache:
                code_paths_cache[cid] = store.code_paths(cid)
            linked = path in code_paths_cache[cid]
            cid_q = quote(cid, safe="")
            cb_html = f'<a class="sh-cb" href="/c/{cid_q}" title="{ui.esc(cb_name)}">{ui.esc(cb_name)}</a>'
            flink_html = ui.file_link(cid, path, linked=linked)
            ln_html = f'<span class="sh-ln muted">line {line_no:,}</span>' if line_no > 0 else '<span class="sh-ln muted">–</span>'
            place_htmls.append(f'<div class="sh-place">{cb_html}<span class="muted">·</span>{flink_html}{ln_html}</div>')
            sort_text_parts.append(f"{cb_name} {path}")
        rows.append([
            (f'<span class="sh-lines">{lines:,}</span>', lines),
            (f'<div class="sh-places">{"".join(place_htmls)}</div>', " ".join(sort_text_parts).lower()),
        ])

    tbl = ui.table(
        [("Lines", "r"), ("Places", "")],
        rows,
        table_id="shared-table",
        sortable=True,
        empty="No code is repeated between codebases.",
    )

    meta_parts = [_count_label(len(rows), "repeated block", "repeated blocks")]
    if isinstance(updated_at, (int, float)) and updated_at > 0:
        meta_parts.append(f"updated {ui.rel_time(updated_at)}")

    head = (
        f'<div class="head shared-head">'
        f'<div><h1>Shared code</h1>'
        f'<div class="meta">{" · ".join(meta_parts)}</div></div>'
        f'<div class="actions">'
        f'<input type="search" class="filter-input" data-filter="#shared-table" '
        f'placeholder="Filter by codebase or file…" aria-label="Filter shared code">'
        f'</div></div>'
    )

    content = (
        f'{head}'
        f'{ui.card("Repeated blocks across codebases", tbl, sub="Longest first", height=620)}'
    )
    return ui.shell("Shared code", content, active_id="shared", extra_css=CSS)
