"""Codebase Loose ends page (/c/<cid>/loose) — PAGES 13, CONTRACTS 2/10/14, R12/R13/R25/R30/R53-R54.

Approved display details (R0b / W38-9..W38-12):
- Stashes are shown as a count in the fact strip (git["stashes"] is an int per R30; lists handled defensively).
- Open-in buttons appear on Extra working folders rows via ui.open_buttons(cid, wt_path, worktree=True) (R13).
- Files not committed link via ui.file_link(cid, path, linked=path in store.code_paths(cid)) (R12) and map
  git porcelain status codes to plain-English tags with the raw code in title.
- 2x2 desktop card grid (1 column at <=760px); fixed-height cards across git, non-git, and never-scanned states;
  Commits not pushed shows short_hash, subject, rel_time in a fixed scroll box; Branches is sortable defaulting
  to newest-first; capped lists note "+ N more" in the card subtitle.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from codestats import store, ui

_COMMITS_CARD_H = 360
_CHANGES_CARD_H = 360
_BRANCHES_CARD_H = 360
_WORKTREES_CARD_H = 260

CSS = """
.loose-facts {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}
.loose-fact {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 10px 12px;
  height: 80px;
  min-width: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  box-shadow: var(--shadow);
}
.loose-fk {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.loose-fv {
  font-size: 15px;
  font-weight: 700;
  color: var(--fg);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.loose-fv.warn { color: var(--amber); }
.loose-fv.good { color: var(--green); }
.loose-fs {
  font-size: 11px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.loose-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  align-items: start;
}
.loose-card .empty-box {
  flex: 1 1 auto;
}
.loose-hash {
  font-size: 12px;
  color: var(--muted);
}
.loose-subj {
  max-width: 340px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.loose-branch {
  display: inline-block;
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
}
.loose-wt-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.loose-wt-row {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 9px 11px;
  background: var(--soft);
  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
}
.loose-wt-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.loose-wt-path {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
}
.loose-wt-time {
  flex: none;
  font-size: 11.5px;
  color: var(--muted);
  white-space: nowrap;
}
.loose-wt-actions {
  display: flex;
  align-items: center;
  min-width: 0;
}
.loose-wt-actions .open-btn {
  height: 26px;
  padding: 0 8px;
  font-size: 11.5px;
  border-radius: 7px;
}
@media (max-width: 1180px) {
  .loose-facts {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 760px) {
  .loose-facts {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .loose-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .loose-subj {
    max-width: 180px;
  }
  .loose-branch {
    max-width: 130px;
  }
}
""".strip()

_CONFLICT_CODES = frozenset({"DD", "AU", "UD", "UA", "DU", "AA", "UU"})


def _porcelain_label(code: str) -> tuple[str, str]:
    c = (code or "")[:2]
    if c == "??":
        return "Untracked", "warn"
    if c == "!!":
        return "Ignored", ""
    if c in _CONFLICT_CODES or "U" in c:
        return "Conflict", "bad"
    if "R" in c:
        return "Renamed", "warn"
    if "C" in c:
        return "Copied", "warn"
    if "D" in c:
        return "Deleted", "bad"
    if "A" in c:
        return "Added", "good"
    if "M" in c:
        return "Modified", "warn"
    return "Changed", "warn"


def _fact_box(label: str, value: str, foot: str = "", cls: str = "", title: str = "") -> str:
    val_cls = f"loose-fv {cls}".strip()
    t_attr = f' title="{ui.esc(title or value)}"'
    foot_html = ui.esc(foot) if foot else "&nbsp;"
    return (
        f'<div class="loose-fact">'
        f'<div class="loose-fk">{ui.esc(label)}</div>'
        f'<div class="{val_cls}"{t_attr}>{ui.esc(value)}</div>'
        f'<div class="loose-fs" title="{ui.esc(foot)}">{foot_html}</div>'
        f'</div>'
    )


def _render_fact_strip(core: dict[str, Any] | None) -> str:
    if not isinstance(core, dict) or not core.get("is_git") or not isinstance(core.get("git"), dict):
        return (
            '<div class="loose-facts">'
            + _fact_box("Branch", "–")
            + _fact_box("Default branch", "–")
            + _fact_box("Upstream", "–")
            + _fact_box("Ahead / behind", "–", foot="as of the last fetch")
            + _fact_box("Remote", "–")
            + _fact_box("Stashes", "–")
            + "</div>"
        )

    g = core["git"]
    branch = str(g.get("branch") or "").strip()
    branch_val = branch if branch else "Detached HEAD"
    branch_cls = "" if branch else "warn"

    default_branch = str(g.get("default_branch") or "").strip() or "–"

    upstream_raw = g.get("upstream")
    upstream = str(upstream_raw).strip() if upstream_raw else ""
    upstream_val = upstream if upstream else "None"

    ahead = g.get("ahead")
    behind = g.get("behind")
    if isinstance(ahead, (int, float)) or isinstance(behind, (int, float)):
        a_n = int(ahead or 0)
        b_n = int(behind or 0)
        ab_val = f"{a_n:,} ahead · {b_n:,} behind"
        ab_cls = "warn" if (a_n > 0 or b_n > 0) else "good"
    else:
        ab_val = "–"
        ab_cls = ""

    has_remote = bool(g.get("has_remote"))
    origin = str(g.get("origin") or "").strip()
    remote_val = "Yes" if has_remote else "No"
    remote_cls = "good" if has_remote else "warn"
    remote_foot = origin if has_remote and origin else ("Configured" if has_remote else "Local only")

    raw_stashes = g.get("stashes")
    if isinstance(raw_stashes, list):
        stash_n = len(raw_stashes)
        stash_title = "\n".join(str(x) for x in raw_stashes[:20]) if raw_stashes else "0"
    else:
        try:
            stash_n = int(raw_stashes or 0)
        except (TypeError, ValueError):
            stash_n = 0
        stash_title = str(stash_n)
    stash_cls = "warn" if stash_n > 0 else ""

    return (
        '<div class="loose-facts">'
        + _fact_box("Branch", branch_val, cls=branch_cls)
        + _fact_box("Default branch", default_branch)
        + _fact_box("Upstream", upstream_val)
        + _fact_box("Ahead / behind", ab_val, foot="as of the last fetch", cls=ab_cls)
        + _fact_box("Remote", remote_val, foot=remote_foot, cls=remote_cls, title=origin or remote_val)
        + _fact_box("Stashes", f"{stash_n:,}", cls=stash_cls, title=stash_title)
        + "</div>"
    )


def _render_unpushed(g: dict[str, Any]) -> str:
    unpushed = g.get("unpushed") if isinstance(g.get("unpushed"), list) else []
    upstream = g.get("upstream")
    ahead_raw = g.get("ahead")
    ahead = int(ahead_raw) if isinstance(ahead_raw, (int, float)) else len(unpushed)

    if unpushed and ahead > len(unpushed):
        sub = f"{ahead:,} total · +{ahead - len(unpushed):,} more"
    elif unpushed:
        sub = f"{len(unpushed):,} commit{'s' if len(unpushed) != 1 else ''}"
    elif upstream:
        sub = "Up to date"
    else:
        sub = "No upstream"

    if not unpushed:
        msg = "Everything is pushed." if upstream else "No upstream branch configured."
        return ui.card("Commits not pushed", ui.empty(msg), sub=ui.esc(sub), cls="loose-card", height=_COMMITS_CARD_H)

    rows = []
    for item in unpushed:
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        short_h = str(item[0] or "")
        subject = str(item[1] or "")
        ts = item[2]
        rows.append([
            f'<span class="mono loose-hash">{ui.esc(short_h)}</span>',
            f'<div class="loose-subj" title="{ui.esc(subject)}">{ui.esc(subject)}</div>',
            f'<span class="muted">{ui.esc(ui.rel_time(ts))}</span>',
        ])

    body = ui.table(
        [("Commit", ""), ("Subject", ""), ("When", "r")],
        rows,
        empty="Everything is pushed.",
    )
    return ui.card("Commits not pushed", body, sub=ui.esc(sub), cls="loose-card", height=_COMMITS_CARD_H)


def _render_changes(cid: str, g: dict[str, Any], code_files: frozenset[str]) -> str:
    changes = g.get("changes") if isinstance(g.get("changes"), list) else []
    dirty_raw = g.get("dirty")
    dirty = int(dirty_raw) if isinstance(dirty_raw, (int, float)) else len(changes)

    if dirty > len(changes) and changes:
        sub = f"{dirty:,} total · +{dirty - len(changes):,} more"
    elif dirty > 0:
        sub = f"{dirty:,} file{'s' if dirty != 1 else ''}"
    else:
        sub = "Clean"

    if not changes:
        return ui.card(
            "Files not committed",
            ui.empty("Working copy is clean."),
            sub=ui.esc(sub),
            cls="loose-card",
            height=_CHANGES_CARD_H,
        )

    rows = []
    for item in changes:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        raw_code = str(item[0] or "")
        raw_path = str(item[1] or "")
        label, tag_cls = _porcelain_label(raw_code)
        tag = f'<span class="tag {tag_cls}" title="{ui.esc(raw_code)}">{ui.esc(label)}</span>'

        if " -> " in raw_path:
            _old, new_part = raw_path.split(" -> ", 1)
            norm_new = new_part.strip().strip('"').replace("\\", "/")
            if norm_new in code_files:
                path_html = ui.file_link(cid, norm_new, linked=True)
            else:
                path_html = ui.file_link(cid, raw_path, linked=False)
        else:
            norm = raw_path.strip().strip('"').replace("\\", "/")
            path_html = ui.file_link(cid, norm, linked=norm in code_files)

        rows.append([tag, path_html])

    body = ui.table(
        [("Status", ""), ("Path", "")],
        rows,
        empty="Working copy is clean.",
    )
    return ui.card("Files not committed", body, sub=ui.esc(sub), cls="loose-card", height=_CHANGES_CARD_H)


def _render_branches(g: dict[str, Any]) -> str:
    branches = g.get("branches") if isinstance(g.get("branches"), list) else []
    default_branch = str(g.get("default_branch") or "")

    unmerged_n = sum(
        1
        for b in branches
        if isinstance(b, (list, tuple)) and len(b) >= 6 and not b[4] and str(b[0]) != default_branch and (b[5] or 0) > 0
    )
    if not branches:
        sub = "None"
        return ui.card(
            "Branches",
            ui.empty("No local branches yet."),
            sub=ui.esc(sub),
            cls="loose-card",
            height=_BRANCHES_CARD_H,
        )

    if len(branches) >= 20:
        sub = f"Showing 20 most recent · {unmerged_n} unmerged" if unmerged_n else "Showing 20 most recent"
    else:
        sub = f"{len(branches)} local · {unmerged_n} unmerged" if unmerged_n else f"{len(branches)} local"

    rows = []
    for item in branches:
        if not isinstance(item, (list, tuple)) or len(item) < 6:
            continue
        b_name = str(item[0] or "")
        b_ts = item[1] if isinstance(item[1], (int, float)) and item[1] > 0 else None
        b_ahead = int(item[2]) if isinstance(item[2], (int, float)) else None
        b_behind = int(item[3]) if isinstance(item[3], (int, float)) else None
        is_cur = bool(item[4])
        not_in_def = int(item[5]) if isinstance(item[5], (int, float)) else 0

        name_html = f'<span class="mono loose-branch" title="{ui.esc(b_name)}">{ui.esc(b_name)}</span>'
        when_html = f'<span class="muted">{ui.esc(ui.rel_time(b_ts))}</span>'

        if b_ahead is None:
            ahead_cell = ('<span class="muted">–</span>', None)
        elif b_ahead > 0:
            ahead_cell = (f'<span class="tag warn">{b_ahead:,}</span>', b_ahead)
        else:
            ahead_cell = (f"{b_ahead:,}", b_ahead)

        if b_behind is None:
            behind_cell = ('<span class="muted">–</span>', None)
        elif b_behind > 0:
            behind_cell = (f'<span class="tag warn">{b_behind:,}</span>', b_behind)
        else:
            behind_cell = (f"{b_behind:,}", b_behind)

        if not_in_def > 0:
            nm_cell = (f'<span class="tag warn">{not_in_def:,}</span>', not_in_def)
        else:
            nm_cell = ('<span class="muted">0</span>', 0)

        cur_cell = ('<span class="tag good">Current</span>', 1) if is_cur else ('<span class="muted">–</span>', 0)

        rows.append([
            (name_html, b_name.lower()),
            (when_html, b_ts),
            ahead_cell,
            behind_cell,
            nm_cell,
            cur_cell,
        ])

    body = ui.table(
        [
            ("Branch", ""),
            ("Last commit", "r"),
            ("Ahead", "r"),
            ("Behind", "r"),
            ("Not merged", "r"),
            ("Current", "center"),
        ],
        rows,
        table_id="loose-branches",
        sortable=True,
        empty="No local branches yet.",
    )
    return ui.card("Branches", body, sub=ui.esc(sub), cls="loose-card", height=_BRANCHES_CARD_H)


def _render_worktrees(cid: str, g: dict[str, Any]) -> str:
    worktrees = g.get("worktrees") if isinstance(g.get("worktrees"), list) else []
    sub = f"{len(worktrees):,} folder{'s' if len(worktrees) != 1 else ''}" if worktrees else "None"

    if not worktrees:
        return ui.card(
            "Extra working folders",
            ui.empty("No extra working folders."),
            sub=ui.esc(sub),
            cls="loose-card",
            height=_WORKTREES_CARD_H,
        )

    parts: list[str] = []
    for item in worktrees:
        if not isinstance(item, (list, tuple)) or not item:
            continue
        wt_path = str(item[0] or "")
        wt_branch = str(item[1] or "") if len(item) >= 2 else ""
        wt_head = str(item[2] or "") if len(item) >= 3 else ""
        wt_ts = item[3] if len(item) >= 4 else None

        branch_label = wt_branch if wt_branch else "Detached"
        branch_title = f"{branch_label} ({wt_head})" if wt_head else branch_label
        path_html = ui.file_link(cid, wt_path, linked=False)
        btns_html = ui.open_buttons(cid, wt_path, worktree=True)

        parts.append(
            f'<div class="loose-wt-row">'
            f'<div class="loose-wt-meta">'
            f'<div class="loose-wt-path">{path_html}</div>'
            f'<span class="tag" title="{ui.esc(branch_title)}">{ui.esc(branch_label)}</span>'
            f'<span class="loose-wt-time num">{ui.esc(ui.rel_time(wt_ts))}</span>'
            f'</div>'
            f'<div class="loose-wt-actions">{btns_html}</div>'
            f'</div>'
        )

    body = f'<div class="loose-wt-list">{"".join(parts)}</div>' if parts else ui.empty("No extra working folders.")
    return ui.card("Extra working folders", body, sub=ui.esc(sub), cls="loose-card", height=_WORKTREES_CARD_H)


def render(cid: str) -> str:
    core = store.load_scan(cid)
    root = store.root_for(cid) or ""
    name = (
        (str(core.get("name")) if isinstance(core, dict) and core.get("name") else "")
        or (Path(root).name if root else "")
        or cid
    )

    facts_html = _render_fact_strip(core)

    if core is None:
        cards_html = (
            '<div class="loose-grid">'
            + ui.card("Commits not pushed", ui.empty("Not scanned yet."), cls="loose-card", height=_COMMITS_CARD_H)
            + ui.card("Files not committed", ui.empty("Not scanned yet."), cls="loose-card", height=_CHANGES_CARD_H)
            + ui.card("Branches", ui.empty("Not scanned yet."), cls="loose-card", height=_BRANCHES_CARD_H)
            + ui.card("Extra working folders", ui.empty("Not scanned yet."), cls="loose-card", height=_WORKTREES_CARD_H)
            + "</div>"
        )
    elif not core.get("is_git") or not isinstance(core.get("git"), dict):
        msg = "Not a git repository, so there is no history or backup to track."
        cards_html = (
            '<div class="loose-grid">'
            + ui.card("Commits not pushed", ui.empty(msg), cls="loose-card", height=_COMMITS_CARD_H)
            + ui.card("Files not committed", ui.empty("Not a git repository."), cls="loose-card", height=_CHANGES_CARD_H)
            + ui.card("Branches", ui.empty("Not a git repository."), cls="loose-card", height=_BRANCHES_CARD_H)
            + ui.card("Extra working folders", ui.empty("Not a git repository."), cls="loose-card", height=_WORKTREES_CARD_H)
            + "</div>"
        )
    else:
        g = core["git"]
        code_files = store.code_paths(cid)
        cards_html = (
            '<div class="loose-grid">'
            + _render_unpushed(g)
            + _render_changes(cid, g, code_files)
            + _render_branches(g)
            + _render_worktrees(cid, g)
            + "</div>"
        )

    content = ui.page_head(cid, "loose") + facts_html + cards_html
    return ui.shell(f"{name} · Loose ends", content, active_id=cid, extra_css=CSS)
