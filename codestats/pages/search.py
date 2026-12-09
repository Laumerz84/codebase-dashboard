"""Full-text code search page (PAGES 15, CONTRACTS 9, R12, R25, R39, W40-10, W40-12).

Approved rules (R0b / R39 / W40-10, W40-12):
- Server-rendered GET /search?q=&scope= calling codestats.search.search() directly (no extra JS).
- Empty/omitted scope defaults to "all"; unknown scope renders 0 matches with a plain note.
- Empty q renders the hint and a fixed 320 px empty frame; 1-char q shows
  "Type at least 2 characters to search." in the same 320 px frame.
- Heading line "<n> matches in <m> codebases in <s> s" counts total matches
  sum(len(g["hits"]) + g["more"]).
- Each codebase group sits in a fixed 320 px card that scrolls inside; file paths present in
  store.code_paths(cid) link to /c/<cid>/file?path=..., others render as plain cut text (R12).
- Matching text is highlighted case-insensitively on raw text before HTML-escaping every segment.
"""
from __future__ import annotations

import re
from urllib.parse import quote

from codestats import search, store, ui

CSS = """
.sr-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.sr-form {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.sr-input {
  flex: 1 1 280px;
  min-width: 0;
  height: 36px;
}
.sr-scope {
  flex: 0 1 220px;
  min-width: 0;
  max-width: 100%;
  height: 36px;
}
.sr-submit {
  height: 36px;
}
.sr-summary {
  height: 22px;
  line-height: 22px;
  font-size: 13px;
  color: var(--muted);
  margin-bottom: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.sr-groups {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.sr-list {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.sr-hit {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 7px 0;
  border-bottom: 1px solid var(--line);
  min-width: 0;
}
.sr-hit:last-child {
  border-bottom: 0;
}
.sr-hit-meta {
  display: flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
}
.sr-line {
  font-family: var(--mono);
  font-size: 11.5px;
  color: var(--muted);
  flex: none;
}
.sr-code {
  display: block;
  font-family: var(--mono);
  font-size: 12px;
  line-height: 1.4;
  color: var(--fg);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.sr-mark {
  background: var(--amber-bg);
  color: var(--amber);
  border-radius: 3px;
  padding: 0 2px;
  font-weight: 600;
}
.sr-more {
  padding: 8px 0 2px;
  font-size: 12px;
  font-weight: 500;
}
.sr-open {
  color: var(--accent);
  font-weight: 500;
}
.sr-open:hover {
  text-decoration: underline;
}
@media (max-width: 760px) {
  .sr-input, .sr-scope {
    flex: 1 1 100%;
    width: 100%;
  }
  .sr-submit {
    width: 100%;
  }
}
"""


def _highlight_plain(text: str, q: str) -> str:
    """Escape raw text and mark case-insensitive plain-text occurrences of q."""
    if not text:
        return ""
    raw = str(text)
    if not q:
        return ui.esc(raw)
    pat = re.compile(re.escape(q), re.IGNORECASE)
    parts: list[str] = []
    pos = 0
    for m in pat.finditer(raw):
        start, end = m.span()
        if end == start:
            continue
        if start > pos:
            parts.append(ui.esc(raw[pos:start]))
        parts.append(f'<mark class="sr-mark">{ui.esc(raw[start:end])}</mark>')
        pos = end
    if pos < len(raw):
        parts.append(ui.esc(raw[pos:]))
    return "".join(parts)


def _safe_cards() -> list[dict]:
    try:
        cards = store.load_cards()
        return list(cards) if isinstance(cards, list) else []
    except Exception:
        return []


def _safe_code_paths(cid: str) -> frozenset[str]:
    try:
        return store.code_paths(cid)
    except Exception:
        return frozenset()


def _render_form(q_str: str, eff_scope: str, cards: list[dict]) -> str:
    all_sel = " selected" if eff_scope == "all" else ""
    opts = [f'<option value="all"{all_sel}>All codebases</option>']
    for c in cards:
        cid = str(c.get("cid") or "")
        if not cid:
            continue
        name = str(c.get("name") or cid)
        sel = " selected" if eff_scope == cid else ""
        opts.append(f'<option value="{ui.esc(cid)}"{sel}>{ui.esc(name)}</option>')
    return (
        f'<form class="sr-form" action="/search" method="get" role="search">'
        f'<input class="sr-input" type="search" name="q" value="{ui.esc(q_str)}" '
        f'placeholder="Search text across codebases\u2026" autocomplete="off" aria-label="Search query">'
        f'<select class="sr-scope" name="scope" aria-label="Codebase scope">{"".join(opts)}</select>'
        f'<button type="submit" class="btn sr-submit">{ui.icon("search", 14)}<span>Search</span></button>'
        f'</form>'
    )


def _render_group(group: dict, q_str: str) -> str:
    cid = str(group.get("cid") or "")
    name = str(group.get("name") or cid or "Codebase")
    hits = group.get("hits") if isinstance(group.get("hits"), list) else []
    more = int(group.get("more") or 0)
    total_in_group = len(hits) + more

    code_set = _safe_code_paths(cid) if cid else frozenset()
    rows: list[str] = []
    for hit in hits:
        if not isinstance(hit, (list, tuple)) or len(hit) < 3:
            continue
        rel = str(hit[0]).replace("\\", "/")
        try:
            lineno = int(hit[1])
        except (TypeError, ValueError):
            lineno = 0
        line_text = str(hit[2] if hit[2] is not None else "")
        flink = ui.file_link(cid, rel, linked=(rel in code_set))
        marked = _highlight_plain(line_text, q_str)
        rows.append(
            f'<div class="sr-hit">'
            f'<div class="sr-hit-meta">{flink}<span class="sr-line num">:{lineno}</span></div>'
            f'<code class="sr-code">{marked}</code>'
            f'</div>'
        )
    if more > 0:
        rows.append(f'<div class="sr-more muted num">{more:,} more</div>')

    body = f'<div class="sr-list">{"".join(rows)}</div>' if rows else ui.empty("No matches.", 240)
    match_word = "match" if total_in_group == 1 else "matches"
    open_link = f' \u00b7 <a class="sr-open" href="/c/{quote(cid, safe="")}">Open</a>' if cid else ""
    sub = f'<span class="num">{total_in_group:,} {match_word}</span>{open_link}'
    return ui.card(name, body, sub=sub, height=320)


def render(q: str = "", scope: str = "all") -> str:
    """Render /search?q=&scope= (PAGES 15, R12, R39, W40-10, W40-12)."""
    q_str = "" if q is None else str(q)
    q_trimmed = q_str.strip()
    eff_scope = ("" if scope is None else str(scope)).strip() or "all"

    cards = _safe_cards()
    known_cids = {str(c.get("cid") or "") for c in cards if c.get("cid")}
    form_html = _render_form(q_str, eff_scope, cards)

    if not q_trimmed:
        summary = "Plain-text, case-insensitive search across your codebases."
        results_html = ui.card(
            "Results",
            ui.empty("Enter a word or phrase above to search across your codebases.", 240),
            height=320,
        )
    elif len(q_trimmed) < 2:
        summary = "Type at least 2 characters to search."
        results_html = ui.card(
            "Results",
            ui.empty("Type at least 2 characters to search.", 240),
            height=320,
        )
    elif eff_scope != "all" and eff_scope not in known_cids:
        summary = "0 matches in 0 codebases in 0.00 s \u00b7 Unknown codebase scope."
        results_html = ui.card(
            "Results",
            ui.empty("That codebase is not in your list.", 240),
            height=320,
        )
    else:
        try:
            res = search.search(q_str, scope=eff_scope)
        except Exception:
            res = {"q": q_str, "seconds": 0.0, "groups": []}
        groups = res.get("groups") if isinstance(res, dict) and isinstance(res.get("groups"), list) else []
        try:
            seconds = float(res.get("seconds") or 0.0) if isinstance(res, dict) else 0.0
        except (TypeError, ValueError):
            seconds = 0.0

        total_matches = sum(
            len(g.get("hits") or []) + int(g.get("more") or 0)
            for g in groups
            if isinstance(g, dict)
        )
        n_cb = len(groups)
        m_word = "match" if total_matches == 1 else "matches"
        c_word = "codebase" if n_cb == 1 else "codebases"
        summary = f"{total_matches:,} {m_word} in {n_cb:,} {c_word} in {seconds:.2f} s"

        if groups:
            results_html = "".join(
                _render_group(g, q_str) for g in groups if isinstance(g, dict)
            )
        else:
            results_html = ui.card(
                "Results",
                ui.empty(f'No matches for "{q_str}".', 240),
                height=320,
            )

    content = (
        f'<div class="sr-head"><h1>Search</h1></div>'
        f'{form_html}'
        f'<div class="sr-summary">{ui.esc(summary)}</div>'
        f'<div class="sr-groups">{results_html}</div>'
    )
    title = f"Search: {q_trimmed}" if q_trimmed else "Search"
    return ui.shell(title, content, active_id="", search_value=q_str, extra_css=CSS)
