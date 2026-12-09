"""Codebase Compare page (/c/<cid>/compare?a=&b=) (PAGES 12, R25, R53).

Rules (R0b / W37-7, W37-9, W37-10, W37-11):
- Query params `a` and `b` carry exact `str(scan["at"])` from `store.load_history(cid)`.
- Blank or unmatched `a`/`b` fall back to defaults: `a` = scan before latest, `b` = latest.
- Dropdowns list saved scans by label, newest first, inside a GET form.
- Table rows compare B against A (`change = B - A`, `percent = ui.pill(B, A, invert=...)`),
  with TODOs, Dependencies, and Uncommitted files inverted; missing keys show "–".
- Uses `ui.page_head(cid, "trends")` and includes a link back to `/c/<cid>/trends`.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from codestats import store, ui

# (label, history key, value kind, invert pill)
_ROWS: tuple[tuple[str, str, str, bool], ...] = (
    ("Lines of code", "loc", "int", False),
    ("Files", "files", "int", False),
    ("Disk size", "bytes", "bytes", False),
    ("Test ratio", "test_ratio", "ratio", False),
    ("TODOs", "todos", "int", True),
    ("Dependencies", "deps", "int", True),
    ("Commits 26 wk", "commits_26w", "int", False),
    ("Comment lines", "comments", "int", False),
    ("Uncommitted files", "dirty", "int", True),
)

_CARD_HEIGHT = 450

CSS = """
.cmp-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 14px;
  margin-bottom: 14px;
}
.cmp-form {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
  min-width: 0;
}
.cmp-field {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.cmp-lbl {
  font-size: 12px;
  font-weight: 600;
  color: var(--muted);
  white-space: nowrap;
}
.cmp-field select {
  width: 185px;
  max-width: 100%;
  min-width: 0;
  height: 32px;
  padding: 0 8px;
  font-size: 12.5px;
}
.cmp-card .card-body {
  overflow: auto;
}
.cmp-card .empty-box {
  flex: 1 1 auto;
}
.cmp-metric {
  font-weight: 500;
}
@media (max-width: 760px) {
  .cmp-bar {
    flex-direction: column;
    align-items: stretch;
  }
  .cmp-form {
    flex-direction: column;
    align-items: stretch;
  }
  .cmp-field {
    width: 100%;
  }
  .cmp-field select {
    flex: 1 1 auto;
    width: auto;
  }
}
"""


def _codebase_name(cid: str) -> str:
    card = store.load_json(cid, "card")
    if isinstance(card, dict) and card.get("name"):
        return str(card["name"])
    core = store.load_scan(cid)
    if isinstance(core, dict) and core.get("name"):
        return str(core["name"])
    root = store.root_for(cid)
    if root:
        return Path(root).name or root
    return cid


def _scan_key(scan: dict) -> str:
    return str(scan["at"])


def _scan_label(scan: dict) -> str:
    lbl = scan.get("label")
    if lbl:
        return str(lbl)
    return ui.rel_time(scan.get("at"))


def _find_scan(scans: list[dict], raw: str) -> dict | None:
    key = (raw or "").strip()
    if not key:
        return None
    for s in scans:
        if _scan_key(s) == key:
            return s
    try:
        target = float(key)
    except ValueError:
        return None
    for s in scans:
        if float(s["at"]) == target:
            return s
    return None


def _num(scan: dict, key: str) -> float | None:
    val = scan.get(key)
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    return float(val)


def _fmt_val(val: float | None, kind: str) -> str:
    if val is None:
        return "–"
    if kind == "bytes":
        return ui.fmt_bytes(val)
    if kind == "ratio":
        return f"{val:.2f}"
    return f"{int(round(val)):,}"


def _fmt_delta(a_val: float | None, b_val: float | None, kind: str) -> str:
    if a_val is None or b_val is None:
        return "–"
    diff = b_val - a_val
    if kind == "bytes":
        if abs(diff) < 0.5:
            return "0 B"
        sign = "+" if diff > 0 else "-"
        return f"{sign}{ui.fmt_bytes(abs(diff))}"
    if kind == "ratio":
        if abs(diff) < 0.005:
            return "0.00"
        return f"{diff:+.2f}"
    d = int(round(b_val)) - int(round(a_val))
    if d == 0:
        return "0"
    return f"{d:+,}"


def _fmt_pct(a_val: float | None, b_val: float | None, invert: bool) -> str:
    if a_val is None or b_val is None:
        return '<span class="muted">–</span>'
    return ui.pill(b_val, a_val, invert=invert)


def _options_html(scans_newest_first: list[dict], selected: dict | None) -> str:
    if not scans_newest_first:
        return '<option value="">No saved scans</option>'
    parts: list[str] = []
    for s in scans_newest_first:
        sel = " selected" if s is selected else ""
        parts.append(
            f'<option value="{ui.esc(_scan_key(s))}"{sel}>{ui.esc(_scan_label(s))}</option>'
        )
    return "".join(parts)


def render(cid: str, a: str = "", b: str = "") -> str:
    cid_q = quote(str(cid), safe="")
    name = _codebase_name(cid)

    raw_scans = store.load_history(cid)
    valid = [
        s for s in raw_scans
        if isinstance(s, dict) and isinstance(s.get("at"), (int, float))
    ]
    valid.sort(key=lambda s: float(s["at"]))
    newest_first = list(reversed(valid))

    has_two = len(valid) >= 2
    if has_two:
        scan_a = _find_scan(valid, a) or valid[-2]
        scan_b = _find_scan(valid, b) or valid[-1]
    else:
        scan_a = valid[0] if valid else None
        scan_b = valid[0] if valid else None

    dis = "" if has_two else " disabled"
    form_html = (
        f'<div class="cmp-bar">'
        f'<form class="cmp-form" method="get" action="/c/{cid_q}/compare">'
        f'<label class="cmp-field"><span class="cmp-lbl">Scan A</span>'
        f'<select name="a" aria-label="Scan A"{dis}>{_options_html(newest_first, scan_a)}</select></label>'
        f'<label class="cmp-field"><span class="cmp-lbl">Scan B</span>'
        f'<select name="b" aria-label="Scan B"{dis}>{_options_html(newest_first, scan_b)}</select></label>'
        f'<button type="submit" class="btn"{dis}>Compare</button>'
        f'</form>'
        f'<a class="chip" href="/c/{cid_q}/trends">{ui.icon("arrow-left", 14)}<span>Back to trends</span></a>'
        f'</div>'
    )

    if has_two and scan_a is not None and scan_b is not None:
        headers = [
            ("Metric", ""),
            ("A", "r"),
            ("B", "r"),
            ("Change", "r"),
            ("Percent", "r"),
        ]
        rows = []
        for label, key, kind, invert in _ROWS:
            av = _num(scan_a, key)
            bv = _num(scan_b, key)
            rows.append([
                f'<span class="cmp-metric">{ui.esc(label)}</span>',
                ui.esc(_fmt_val(av, kind)),
                ui.esc(_fmt_val(bv, kind)),
                ui.esc(_fmt_delta(av, bv, kind)),
                _fmt_pct(av, bv, invert),
            ])
        table_html = ui.table(headers, rows, table_id="compare-table")
        sub_html = f'{ui.esc(_scan_label(scan_a))} &rarr; {ui.esc(_scan_label(scan_b))}'
        card_html = ui.card("Compare scans", table_html, sub=sub_html, cls="cmp-card", height=_CARD_HEIGHT)
    else:
        card_html = ui.card(
            "Compare scans",
            ui.empty("Needs two saved scans."),
            cls="cmp-card",
            height=_CARD_HEIGHT,
        )

    content = ui.page_head(cid, "trends") + form_html + card_html
    return ui.shell(f"{name} · Compare", content, active_id=cid, extra_css=CSS)
