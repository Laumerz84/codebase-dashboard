"""Parts bin page (/parts): reusable parts and features from briefings (PAGES 16).

Approved rules (R0b, R10, R12, R25, R28, W41-10):
- Counts <m> over non-missing codebases in recent.json and <n> over those with a saved
  "about" briefing; "Write the missing briefings" appears only when briefings are not
  "off" and at least one non-missing scanned codebase lacks an "about" briefing.
- The button uses data-brief="about" data-id="missing" (POST /api/brief, R10).
- One filter box uses data-filter="#parts-table, #features-table" (R10) to filter both.
- A reusable part's "where" is linked via ui.file_link only when it equals a code path
  in store.code_paths(cid) exactly (R12).
"""
from __future__ import annotations

from urllib.parse import quote

from codestats import brief, settings, store, ui

CSS = """
.parts-head .actions { max-width: 100%; }
.parts-name {
  display: inline-block;
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
  font-weight: 600;
}
.parts-what {
  display: inline-block;
  max-width: 440px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
  color: var(--muted);
}
.parts-cb {
  display: inline-block;
  max-width: 170px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
  color: var(--accent);
  font-weight: 500;
}
.parts-cb:hover { text-decoration: underline; }
.parts-where {
  display: inline-block;
  max-width: 280px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
}
@media (max-width: 760px) {
  .parts-head .filter-input { width: 100%; }
}
"""


def _safe_brief(cid: str) -> dict | None:
    try:
        loaded = brief.load(cid)
    except Exception:
        return None
    if not isinstance(loaded, dict):
        return None
    about = loaded.get("about")
    if not isinstance(about, dict):
        return None
    data = about.get("data")
    return data if isinstance(data, dict) else None


def _count_label(n: int, singular: str, plural: str) -> str:
    return f"1 {singular}" if n == 1 else f"{n:,} {plural}"


def render() -> str:
    cards = store.load_cards()
    active_cards = [c for c in cards if isinstance(c, dict) and c.get("cid") and not c.get("missing")]
    total_m = len(active_cards)

    cfg = settings.load() or {}
    briefs_mode = str(cfg.get("briefs") or "auto")

    briefed_n = 0
    missing_scanned = 0
    part_items: list[tuple[str, str, str, str, str]] = []
    feat_items: list[tuple[str, str, str, str]] = []
    code_paths_cache: dict[str, frozenset[str]] = {}

    for card in active_cards:
        cid = str(card.get("cid") or "")
        cb_name = str(card.get("name") or cid)
        about = _safe_brief(cid)
        if about is None:
            if card.get("scanned_ts") is not None:
                missing_scanned += 1
            continue

        briefed_n += 1

        raw_parts = about.get("reusable_parts")
        if isinstance(raw_parts, list) and raw_parts:
            if cid not in code_paths_cache:
                code_paths_cache[cid] = store.code_paths(cid)
            for item in raw_parts:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                what = str(item.get("what") or "").strip()
                where = str(item.get("where") or "").strip()
                if not name and not what and not where:
                    continue
                part_items.append((name, what, cid, cb_name, where))

        raw_feats = about.get("features")
        if isinstance(raw_feats, list):
            for item in raw_feats:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                what = str(item.get("what") or "").strip()
                if not name and not what:
                    continue
                feat_items.append((name, what, cid, cb_name))

    # Stable order by name (PAGES 1 rule 3).
    part_items.sort(key=lambda r: (r[0].lower(), r[3].lower(), r[4].lower(), r[1].lower()))
    feat_items.sort(key=lambda r: (r[0].lower(), r[3].lower(), r[1].lower()))

    part_rows = []
    for name, what, cid, cb_name, where in part_items:
        cid_q = quote(cid, safe="")
        cb_html = f'<a class="parts-cb" href="/c/{cid_q}" title="{ui.esc(cb_name)}">{ui.esc(cb_name)}</a>'
        if where:
            linked = where in code_paths_cache.get(cid, frozenset())
            where_html = f'<span class="parts-where">{ui.file_link(cid, where, linked=linked)}</span>'
        else:
            where_html = '<span class="muted">–</span>'
        part_rows.append([
            (f'<span class="parts-name" title="{ui.esc(name)}">{ui.esc(name or "–")}</span>', name.lower()),
            (f'<span class="parts-what" title="{ui.esc(what)}">{ui.esc(what or "–")}</span>', what.lower()),
            (cb_html, cb_name.lower()),
            (where_html, where.lower()),
        ])

    feat_rows = []
    for name, what, cid, cb_name in feat_items:
        cid_q = quote(cid, safe="")
        cb_html = f'<a class="parts-cb" href="/c/{cid_q}" title="{ui.esc(cb_name)}">{ui.esc(cb_name)}</a>'
        feat_rows.append([
            (f'<span class="parts-name" title="{ui.esc(name)}">{ui.esc(name or "–")}</span>', name.lower()),
            (f'<span class="parts-what" title="{ui.esc(what)}">{ui.esc(what or "–")}</span>', what.lower()),
            (cb_html, cb_name.lower()),
        ])

    parts_tbl = ui.table(
        [("Name", ""), ("What", ""), ("Codebase", ""), ("Where", "")],
        part_rows,
        table_id="parts-table",
        sortable=True,
        empty="No reusable parts yet. Briefings fill this in.",
    )
    feats_tbl = ui.table(
        [("Name", ""), ("What", ""), ("Codebase", "")],
        feat_rows,
        table_id="features-table",
        sortable=True,
        empty="No features yet. Briefings fill this in.",
    )

    missing_btn = ""
    if missing_scanned > 0 and briefs_mode != "off":
        missing_btn = (
            f'<button type="button" class="btn" data-brief="about" data-id="missing">'
            f'{ui.icon("sparkle", 14)}<span>Write the missing briefings</span></button>'
        )

    head = (
        f'<div class="head parts-head">'
        f'<div><h1>Parts bin</h1>'
        f'<div class="meta">From briefings of {briefed_n:,} of {total_m:,} codebases</div></div>'
        f'<div class="actions">'
        f'<input type="search" class="filter-input" data-filter="#parts-table, #features-table" '
        f'placeholder="Filter parts and features…" aria-label="Filter parts and features">'
        f'{missing_btn}'
        f'</div></div>'
    )

    content = (
        f'{head}'
        f'<div class="stack">'
        f'{ui.card("Reusable parts", parts_tbl, sub=_count_label(len(part_rows), "part", "parts"), height=360)}'
        f'{ui.card("Features", feats_tbl, sub=_count_label(len(feat_rows), "feature", "features"), height=360)}'
        f'</div>'
    )
    return ui.shell("Parts bin", content, active_id="parts", extra_css=CSS)
