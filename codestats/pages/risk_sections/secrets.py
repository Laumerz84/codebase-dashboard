"""Risks section: Things that look like secrets (PAGES 9, CONTRACTS 6.6, R12, R24, R25, W34)."""
from __future__ import annotations

from codestats import store, ui

CSS = """
.rsec-wrap {
  display: flex;
  flex-direction: column;
  gap: 10px;
  flex: none;
  min-width: 0;
}
.rsec-sub {
  font-size: 11px;
  font-weight: 600;
  color: var(--muted);
  text-transform: uppercase;
  letter-spacing: 0.05em;
  padding: 2px 2px 0;
}
.rsec-mask {
  font-family: var(--mono);
  font-size: 12px;
}
.rsec-note {
  padding: 2px 2px 0;
}
"""


def _fmt_line(line: object) -> tuple[str, int]:
    try:
        ln = int(line) if line is not None else 0
    except (TypeError, ValueError):
        ln = 0
    if ln <= 0:
        return '<span class="muted">–</span>', 0
    return f"{ln:,}", ln


def render(cid: str) -> str:
    """Render the body of the Things that look like secrets risks card."""
    data = store.load_analysis(cid, "secrets")
    core = store.load_scan(cid)
    if data is None:
        if core is None:
            return ui.empty("Not scanned yet.", 200)
        return ui.empty("Not measured.", 200)

    is_git = bool(isinstance(core, dict) and core.get("is_git"))
    code_paths = store.code_paths(cid)

    raw_findings = data.get("findings")
    finding_rows: list[list[object]] = []
    if isinstance(raw_findings, list):
        for item in raw_findings:
            if not isinstance(item, (list, tuple)) or len(item) < 4:
                continue
            path = str(item[0] or "")
            if not path:
                continue
            line_html, line_val = _fmt_line(item[1])
            kind = str(item[2] or "")
            mask = str(item[3] or "")
            mask_html = f'<span class="rsec-mask">{ui.esc(mask)}</span>' if mask else '<span class="muted">–</span>'
            finding_rows.append([
                ui.file_link(cid, path, linked=path in code_paths),
                (line_html, line_val),
                ui.esc(kind) if kind else '<span class="muted">–</span>',
                mask_html,
            ])

    raw_blobs = data.get("big_blobs")
    big_blobs_skipped = is_git and raw_blobs is None
    blob_rows: list[list[object]] = []
    if isinstance(raw_blobs, list):
        for item in raw_blobs:
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            path = str(item[0] or "")
            if not path:
                continue
            try:
                size = int(item[1])
            except (TypeError, ValueError):
                size = None
            blob_rows.append([
                ui.file_link(cid, path, linked=path in code_paths),
                (ui.fmt_bytes(size), size if size is not None else 0),
            ])

    if not finding_rows and not blob_rows:
        if big_blobs_skipped:
            return (
                '<div class="rsec-wrap">'
                f'{ui.empty("No possible secrets found.", 168)}'
                '<div class="muted small rsec-note">History object scan skipped (over 200,000 git objects).</div>'
                '</div>'
            )
        msg = "No possible secrets or large git objects found." if is_git else "No possible secrets found."
        return ui.empty(msg, 200)

    parts: list[str] = []
    if finding_rows:
        headers = [("File", ""), ("Line", "r"), ("Kind", ""), ("Mask", "")]
        parts.append(ui.table(headers, finding_rows))
    else:
        parts.append('<div class="muted small rsec-note">No possible secrets found.</div>')

    if blob_rows:
        parts.append('<div class="rsec-sub">Large git objects</div>')
        parts.append(ui.table([("File", ""), ("Size", "r")], blob_rows))
    elif big_blobs_skipped:
        parts.append(
            '<div class="muted small rsec-note">History object scan skipped (over 200,000 git objects).</div>'
        )

    return f'<div class="rsec-wrap">{"".join(parts)}</div>'
