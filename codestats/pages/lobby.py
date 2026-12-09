"""Codebase Lobby tab (/c/<cid>/lobby) and shared lobby rendering helpers (PAGES 17, LOBBY 8, R2, R35, R36).

Approved W42 details (R0b, R36):
- view(cid) never calls gh (R2); "Join lobby" errors (e.g. gh not signed in) display inline and in toast.
- Leave confirmation uses a fixed-overlay dialog (zero layout shift) with three choices:
  keep status (remove=0), remove status (remove=1), and cancel.
- Member "last seen" displays seen_ts, falling back to at.
- Per-lobby error renders in a reserved fixed-height slot so showing/clearing it causes zero layout shift.
- Only https://github.com/ URLs are linkified in messages; all untrusted text is HTML-escaped.
"""
from __future__ import annotations

import re
from urllib.parse import quote

from codestats import ui
from codestats.lobby import sync

GITHUB_URL_PREFIX = "https://github.com/"
_GITHUB_URL_RE = re.compile(r"https://github\.com/[^\s<>'\"()]+")
_TRAILING_PUNCT = ".,;:!?"

CSS = """
.lb-root{display:flex;flex-direction:column;gap:12px;min-width:0}
.lb-intro{display:flex;flex-direction:column;gap:14px;min-width:0}
.lb-lead{margin:0;color:var(--fg);line-height:1.5}
.lb-explain-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.lb-explain-box{background:var(--soft);border:1px solid var(--line);border-radius:10px;padding:12px 14px;min-width:0}
.lb-explain-box h3{margin:0 0 6px;font-size:12.5px;font-weight:600;color:var(--fg)}
.lb-explain-box ul{margin:0;padding-left:18px;font-size:12.5px;color:var(--muted);line-height:1.55}
.lb-where{margin:0;font-size:12.5px;color:var(--muted)}
.lb-where b{color:var(--fg)}
.lb-join-row{display:flex;align-items:center;gap:12px;min-height:36px;flex-wrap:wrap}
.lb-inline-err{font-size:12.5px;color:var(--red);min-height:18px;line-height:18px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%}
.lb-why{margin:0;padding:10px 12px;border-radius:10px;background:var(--soft);border:1px solid var(--line);color:var(--muted);font-size:12.5px}
.lb-msgs{flex:none;overflow-y:auto;overflow-x:hidden;display:flex;flex-direction:column;gap:8px;padding:4px 6px 4px 2px;background:var(--soft);border:1px solid var(--line);border-radius:10px}
.lb-empty{margin:auto;padding:20px 12px;text-align:center;font-size:13px}
.lb-msg{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 11px;min-width:0;flex:none}
.lb-msg.lb-mine{border-color:var(--accent);background:var(--accent-soft)}
.lb-msg-head{display:flex;align-items:center;gap:8px;margin-bottom:4px;font-size:12px;min-width:0;flex-wrap:wrap}
.lb-author{font-weight:600;color:var(--fg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:180px}
.lb-time{font-size:11.5px;margin-left:auto;white-space:nowrap;flex:none}
.lb-cb-tag{display:inline-flex;align-items:center;padding:1px 7px;border-radius:999px;font-size:11px;font-weight:600;background:var(--soft);color:var(--accent);border:1px solid var(--line);max-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:none}
.lb-cb-tag:hover{border-color:var(--accent)}
.lb-text{font-size:13px;line-height:1.45;color:var(--fg);overflow-wrap:anywhere;word-break:break-word;white-space:normal}
.lb-link{color:var(--accent);text-decoration:underline;text-underline-offset:2px}
.lb-link:hover{filter:brightness(1.12)}
.lb-compose{flex:none;display:flex;flex-direction:column;gap:8px;margin-top:10px;min-width:0}
.lb-compose-row{display:flex;align-items:stretch;gap:8px;min-width:0}
.lb-input{flex:1 1 auto;min-width:0;height:56px;min-height:56px;max-height:56px;resize:none;padding:8px 10px;font-size:13px;line-height:1.35}
.lb-post-btn{height:56px;padding:0 16px;flex:none}
.lb-cb-select{width:100%;max-width:280px;height:34px;font-size:12.5px}
.lb-loose-body{flex:1 1 auto;min-height:0;overflow-y:auto;overflow-x:hidden;display:flex;flex-direction:column;gap:12px;padding-right:4px}
.lb-members{display:flex;flex-direction:column;gap:10px;min-width:0}
.lb-member{background:var(--soft);border:1px solid var(--line);border-radius:10px;padding:10px 12px;display:flex;flex-direction:column;gap:6px;min-width:0}
.lb-member-head{display:flex;align-items:center;gap:8px;min-width:0;flex-wrap:wrap}
.lb-member-login{font-weight:600;font-size:13px;color:var(--fg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:180px}
.lb-active-dot{display:inline-block;width:8px;height:8px;border-radius:50%;flex:none;background:transparent;border:1.5px solid var(--line)}
.lb-active-dot.on{background:var(--green);border-color:var(--green);box-shadow:0 0 0 2px var(--green-bg)}
.lb-member-seen{margin-left:auto;font-size:11.5px;white-space:nowrap}
.lb-member-meta{display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:12px;min-width:0}
.lb-branch{display:inline-block;padding:1px 7px;border-radius:6px;background:var(--card);border:1px solid var(--line);font-size:11.5px;max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.lb-subhead{font-size:11.5px;font-weight:600;color:var(--muted);margin-top:2px}
.lb-sublist{margin:0;padding-left:16px;font-size:12px;color:var(--fg);display:flex;flex-direction:column;gap:2px}
.lb-sublist li{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.lb-prs{display:flex;flex-direction:column;gap:6px;padding-top:8px;border-top:1px solid var(--line);min-width:0}
.lb-section-title{font-size:12px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);margin:0 0 2px}
.lb-pr{display:flex;align-items:baseline;gap:7px;padding:6px 9px;background:var(--soft);border:1px solid var(--line);border-radius:8px;font-size:12.5px;min-width:0;flex-wrap:wrap}
.lb-pr-num{font-weight:600;color:var(--muted);flex:none}
.lb-pr-title{flex:1 1 160px;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.lb-pr-meta{font-size:11.5px;color:var(--muted);white-space:nowrap;flex:none}
.lb-foot{display:flex;align-items:center;justify-content:space-between;gap:10px 14px;min-height:44px;padding:8px 14px;background:var(--card);border:1px solid var(--line);border-radius:12px;font-size:12.5px;flex-wrap:wrap}
.lb-foot-info{display:flex;align-items:center;gap:6px;flex-wrap:wrap;color:var(--muted);min-width:0}
.lb-foot-info b{color:var(--fg)}
.lb-err-slot{flex:1 1 180px;min-width:0;height:20px;line-height:20px;font-size:12px;color:var(--red);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;text-align:right}
.lb-dialog-overlay[hidden]{display:none}
.lb-dialog-overlay{position:fixed;inset:0;z-index:1050;background:rgba(15,18,24,0.55);display:flex;align-items:center;justify-content:center;padding:16px}
.lb-dialog{width:460px;max-width:calc(100vw - 32px);background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px;box-shadow:0 20px 50px rgba(0,0,0,0.32);display:flex;flex-direction:column;gap:12px}
.lb-dialog h2{margin:0;font-size:16px;font-weight:700}
.lb-dialog p{margin:0;font-size:13px;color:var(--muted);line-height:1.5}
.lb-dialog-actions{display:flex;align-items:center;justify-content:flex-end;gap:8px;flex-wrap:wrap;margin-top:4px}
.lb-group{display:flex;flex-direction:column;gap:8px;padding-bottom:10px;border-bottom:1px solid var(--line);min-width:0}
.lb-group:last-child{border-bottom:0;padding-bottom:0}
.lb-group-head{display:flex;align-items:center;gap:8px;min-width:0;flex-wrap:wrap}
.lb-group-name{font-weight:700;font-size:13.5px;color:var(--fg)}
.lb-group-name:hover{color:var(--accent)}
.lb-group-err{font-size:11.5px;color:var(--red);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%;height:18px;line-height:18px}
.lb-join-list{display:flex;flex-direction:column;gap:6px;min-width:0}
.lb-join-item{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 12px;background:var(--soft);border:1px solid var(--line);border-radius:9px;min-width:0}
.lb-join-item:hover{border-color:var(--accent)}
.lb-join-item-name{font-weight:600;color:var(--fg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.lb-join-item-repo{font-size:12px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:none;max-width:50%}
@media (max-width:760px){
  .lb-explain-grid{grid-template-columns:minmax(0,1fr)}
  .lb-err-slot{text-align:left;flex-basis:100%}
  .lb-compose-row{flex-direction:column}
  .lb-post-btn{height:36px;width:100%}
  .lb-cb-select{max-width:none}
}
"""


def safe_github_url(url: object) -> str:
    """Return a trimmed URL only when it starts with https://github.com/."""
    if not isinstance(url, str):
        return ""
    s = url.strip()
    return s if s.startswith(GITHUB_URL_PREFIX) else ""


def format_message_text(text: object) -> str:
    """Escape message text, preserve line breaks, and linkify https://github.com/ URLs only."""
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    parts: list[str] = []
    pos = 0
    for m in _GITHUB_URL_RE.finditer(raw):
        start, end = m.span()
        if start > pos:
            parts.append(ui.esc(raw[pos:start]).replace("\n", "<br>"))
        url = m.group(0)
        tail = ""
        while url and url[-1] in _TRAILING_PUNCT:
            tail = url[-1] + tail
            url = url[:-1]
        if url.startswith(GITHUB_URL_PREFIX) and len(url) > len(GITHUB_URL_PREFIX):
            eu = ui.esc(url)
            parts.append(
                f'<a class="lb-link" href="{eu}" target="_blank" rel="noopener noreferrer">{eu}</a>'
            )
        else:
            parts.append(ui.esc(url))
        if tail:
            parts.append(ui.esc(tail))
        pos = end
    if pos < len(raw):
        parts.append(ui.esc(raw[pos:]).replace("\n", "<br>"))
    return "".join(parts)


def render_explain_boxes() -> str:
    """Render the exact LOBBY 4 list of what is shared and what is never shared."""
    return (
        '<div class="lb-explain-grid">'
        '<div class="lb-explain-box">'
        '<h3>What is shared</h3>'
        '<ul>'
        '<li>Current branch name and active-now status</li>'
        '<li>Unpushed commit count and commit subjects (secrets redacted)</li>'
        '<li>Uncommitted file count (count only)</li>'
        '<li>Unmerged branch names with commit counts</li>'
        '<li>Extra working folder branch names</li>'
        '</ul></div>'
        '<div class="lb-explain-box">'
        '<h3>Never shared</h3>'
        '<ul>'
        '<li>File contents or names of uncommitted files</li>'
        '<li>Folder paths on your PC</li>'
        '<li>Claude session titles</li>'
        '<li>Secrets analyzer findings</li>'
        '<li>Briefings</li>'
        '</ul></div>'
        '</div>'
    )


def render_message_html(msg: dict, codebase_tag: tuple[str, str] | None = None, msg_cid: str = "") -> str:
    """Render one lobby message item; all fields escaped."""
    mid = msg.get("id")
    mid_str = "" if mid is None else str(mid)
    login = str(msg.get("login") or "unknown")
    ts = msg.get("ts")
    ts_attr = "" if ts is None else str(ts)
    mine = bool(msg.get("mine"))
    text_html = format_message_text(msg.get("text") or "")

    tag_html = ""
    if codebase_tag is not None:
        t_cid, t_name = codebase_tag
        href = f"/c/{quote(str(t_cid), safe='')}/lobby"
        tag_html = f'<a class="lb-cb-tag" href="{href}" title="{ui.esc(t_name)}">{ui.esc(t_name)}</a>'

    cls = "lb-msg lb-mine" if mine else "lb-msg"
    return (
        f'<article class="{cls}" data-msg-id="{ui.esc(mid_str)}" data-msg-cid="{ui.esc(msg_cid)}">'
        f'<div class="lb-msg-head">'
        f'{tag_html}'
        f'<span class="lb-author" title="{ui.esc(login)}">{ui.esc(login)}</span>'
        f'<time class="lb-time muted" data-ts="{ui.esc(ts_attr)}">{ui.esc(ui.rel_time(ts))}</time>'
        f'</div>'
        f'<div class="lb-text">{text_html}</div>'
        f'</article>'
    )


def render_member_block(member: dict) -> str:
    """Render one member's loose-ends block (LOBBY 8, W42-12)."""
    login = str(member.get("login") or "unknown")
    active = bool(member.get("active"))
    seen_ts = member.get("seen_ts")
    if seen_ts is None or seen_ts == 0:
        seen_ts = member.get("at")
    seen_attr = "" if seen_ts is None else str(seen_ts)
    seen_label = ui.rel_time(seen_ts)

    branch = str(member.get("branch") or "").strip() or "detached"
    ahead = member.get("ahead")
    dirty = member.get("dirty")
    dirty_n = int(dirty) if isinstance(dirty, int) and not isinstance(dirty, bool) and dirty >= 0 else 0
    unpushed = member.get("unpushed") if isinstance(member.get("unpushed"), list) else []
    branches = member.get("branches") if isinstance(member.get("branches"), list) else []
    worktrees = member.get("worktrees") if isinstance(member.get("worktrees"), list) else []

    active_dot = '<span class="lb-active-dot on" title="Active now"></span>' if active else '<span class="lb-active-dot" title="Idle"></span>'
    active_tag = '<span class="tag good">active</span>' if active else ""

    meta_tags: list[str] = [f'<span class="mono lb-branch" title="{ui.esc(branch)}">{ui.esc(branch)}</span>']
    if isinstance(ahead, int) and not isinstance(ahead, bool):
        a_cls = "tag warn" if ahead > 0 else "tag"
        meta_tags.append(f'<span class="{a_cls}">{ahead} not pushed</span>')
    else:
        meta_tags.append('<span class="tag">no upstream</span>')

    dirty_cls = "tag warn" if dirty_n > 0 else "tag"
    dirty_word = "file" if dirty_n == 1 else "files"
    meta_tags.append(f'<span class="{dirty_cls}">{dirty_n} {dirty_word} not committed</span>')

    details: list[str] = []
    if unpushed:
        items = "".join(f'<li title="{ui.esc(s)}">{ui.esc(s)}</li>' for s in unpushed)
        details.append(f'<div class="lb-subhead">Not pushed</div><ul class="lb-sublist">{items}</ul>')

    if branches:
        b_items = []
        for row in branches:
            if isinstance(row, (list, tuple)) and len(row) >= 2:
                bname, bcnt = str(row[0]), row[1]
                c_word = "commit" if bcnt == 1 else "commits"
                b_items.append(
                    f'<li title="{ui.esc(bname)}"><span class="mono">{ui.esc(bname)}</span> '
                    f'<span class="muted">({ui.esc(bcnt)} {c_word})</span></li>'
                )
        if b_items:
            details.append(
                f'<div class="lb-subhead">Branches not merged</div><ul class="lb-sublist">{"".join(b_items)}</ul>'
            )

    if worktrees:
        wt_items = "".join(f'<li class="mono" title="{ui.esc(w)}">{ui.esc(w)}</li>' for w in worktrees)
        details.append(f'<div class="lb-subhead">Extra working folders</div><ul class="lb-sublist">{wt_items}</ul>')

    if not details and dirty_n == 0 and (not isinstance(ahead, int) or ahead == 0):
        details.append('<div class="muted small">No loose ends.</div>')

    return (
        '<div class="lb-member">'
        '<div class="lb-member-head">'
        f'{active_dot}'
        f'<span class="lb-member-login" title="{ui.esc(login)}">{ui.esc(login)}</span>'
        f'{active_tag}'
        f'<span class="lb-member-seen muted" data-ts="{ui.esc(seen_attr)}">seen {ui.esc(seen_label)}</span>'
        '</div>'
        f'<div class="lb-member-meta">{"".join(meta_tags)}</div>'
        f'{"".join(details)}'
        '</div>'
    )


def render_prs_section(prs: list[dict]) -> str:
    """Render the Open pull requests list (LOBBY 8)."""
    rows: list[str] = []
    for pr in prs:
        if not isinstance(pr, dict):
            continue
        num = pr.get("number")
        title = str(pr.get("title") or "")
        login = str(pr.get("login") or "")
        draft = bool(pr.get("draft"))
        updated_ts = pr.get("updated_ts")
        url = safe_github_url(pr.get("url"))

        if url:
            title_html = (
                f'<a class="lb-link lb-pr-title" href="{ui.esc(url)}" target="_blank" '
                f'rel="noopener noreferrer" title="{ui.esc(title)}">{ui.esc(title)}</a>'
            )
        else:
            title_html = f'<span class="lb-pr-title" title="{ui.esc(title)}">{ui.esc(title)}</span>'

        draft_html = '<span class="tag warn">draft</span>' if draft else ""
        upd_attr = "" if updated_ts is None else str(updated_ts)
        rows.append(
            '<div class="lb-pr">'
            f'<span class="lb-pr-num">#{ui.esc(num)}</span>'
            f'{title_html}'
            f'{draft_html}'
            f'<span class="lb-pr-meta">{ui.esc(login)} · '
            f'<span data-ts="{ui.esc(upd_attr)}">{ui.esc(ui.rel_time(updated_ts))}</span></span>'
            '</div>'
        )
    inner = "".join(rows) if rows else '<div class="muted small">No open pull requests.</div>'
    return f'<div class="lb-prs"><div class="lb-section-title">Open pull requests</div>{inner}</div>'


def _render_not_joined(cid: str, view: dict) -> str:
    can_join = bool(view.get("can_join"))
    why_not = str(view.get("why_not") or "Cannot join this lobby.")
    repo = str(view.get("repo") or "")

    where_html = ""
    if can_join and repo:
        where_html = (
            f'<p class="lb-where">Where it goes: one issue named <b>Codestats lobby</b> '
            f'in <b class="mono">{ui.esc(repo)}</b> on GitHub.</p>'
        )

    if can_join:
        action_html = (
            '<div class="lb-join-row">'
            f'<button type="button" class="btn" data-lobby-join="{ui.esc(cid)}">'
            f'{ui.icon("lobby", 14)}<span>Join lobby</span></button>'
            '<span class="lb-inline-err" data-lobby-join-err role="alert"></span>'
            '</div>'
        )
    else:
        action_html = f'<p class="lb-why">{ui.esc(why_not)}</p>'

    inner = (
        '<div class="lb-intro">'
        '<p class="lb-lead">'
        'A shared lobby lets everyone with GitHub access to this repository see one message board '
        'and each other’s loose ends in one place. Everything is stored on a single GitHub issue through '
        'your signed-in <span class="mono">gh</span> command line. Nothing is sent until you join.'
        '</p>'
        f'{render_explain_boxes()}'
        f'{where_html}'
        f'{action_html}'
        '</div>'
    )
    return ui.card("Shared lobby", inner, height=480)


def _render_joined(cid: str, view: dict) -> str:
    repo = str(view.get("repo") or "")
    issue_url = safe_github_url(view.get("issue_url"))
    me = str(view.get("me") or "")
    members = view.get("members") if isinstance(view.get("members"), list) else []
    messages = view.get("messages") if isinstance(view.get("messages"), list) else []
    prs = view.get("prs") if isinstance(view.get("prs"), list) else []
    fetched_ts = view.get("fetched_ts")
    error = str(view.get("error") or "")
    name = str(view.get("name") or cid)

    msgs_sorted = sorted(
        (m for m in messages if isinstance(m, dict)),
        key=lambda m: (float(m.get("ts") or 0.0), int(m.get("id") or 0)),
    )
    if msgs_sorted:
        msgs_html = "".join(render_message_html(m, msg_cid=cid) for m in msgs_sorted)
    else:
        msgs_html = '<div class="lb-empty muted" data-lobby-empty>No messages yet.</div>'

    board_body = (
        f'<div class="lb-msgs" data-lobby-msgs style="height:520px">{msgs_html}</div>'
        f'<form class="lb-compose" data-lobby-post-form data-cid="{ui.esc(cid)}">'
        '<div class="lb-compose-row">'
        '<textarea name="text" class="lb-input" rows="2" maxlength="4000" '
        'placeholder="Write a message…" aria-label="Lobby message"></textarea>'
        '<button type="submit" class="btn lb-post-btn">Post</button>'
        '</div>'
        '</form>'
    )
    left_card = ui.card("Message board", board_body, sub="Newest at the bottom", cls="lb-card", height=704)

    members_sorted = sorted(
        (m for m in members if isinstance(m, dict)),
        key=lambda m: str(m.get("login") or "").lower(),
    )
    if members_sorted:
        members_html = "".join(render_member_block(m) for m in members_sorted)
    else:
        members_html = '<div class="muted small">No member statuses published yet.</div>'

    right_body = (
        '<div class="lb-loose-body">'
        f'<div class="lb-members" data-lobby-members>{members_html}</div>'
        f'<div data-lobby-prs>{render_prs_section(prs)}</div>'
        '</div>'
    )
    right_card = ui.card(
        "Everyone's loose ends",
        right_body,
        sub=f"{len(members_sorted)} {'member' if len(members_sorted) == 1 else 'members'}",
        cls="lb-card",
        height=704,
    )

    gh_link = (
        f'<a class="lb-link" href="{ui.esc(issue_url)}" target="_blank" rel="noopener noreferrer">open on GitHub</a>'
        if issue_url
        else '<span>GitHub issue</span>'
    )
    fetched_attr = "" if fetched_ts is None else str(fetched_ts)
    foot_bar = (
        '<div class="lb-foot">'
        '<div class="lb-foot-info">'
        f'<span>Lobby of <b class="mono">{ui.esc(repo)}</b></span>'
        '<span>·</span>'
        f'{gh_link}'
        '<span>·</span>'
        f'<span>refreshed <span data-lobby-fetched data-ts="{ui.esc(fetched_attr)}">{ui.esc(ui.rel_time(fetched_ts))}</span></span>'
        '</div>'
        f'<span class="lb-err-slot" data-lobby-error title="{ui.esc(error)}">{ui.esc(error)}</span>'
        f'<button type="button" class="btn danger sm" data-lobby-leave-open="{ui.esc(cid)}" '
        f'data-lobby-name="{ui.esc(name)}">Leave lobby</button>'
        '</div>'
    )

    dialog = (
        '<div id="lobby-leave-dialog" class="lb-dialog-overlay" hidden>'
        '<div class="lb-dialog" role="dialog" aria-modal="true" aria-labelledby="lb-leave-title">'
        '<h2 id="lb-leave-title">Leave lobby?</h2>'
        '<p>Stop syncing this lobby with GitHub. You can also delete your status comment from the GitHub issue.</p>'
        '<div class="lb-dialog-actions">'
        '<button type="button" class="btn ghost" data-lobby-leave-cancel>Cancel</button>'
        '<button type="button" class="btn ghost" data-lobby-leave-confirm="0">Leave, keep status</button>'
        '<button type="button" class="btn danger" data-lobby-leave-confirm="1">Leave and remove status</button>'
        '</div>'
        '</div>'
        '</div>'
    )

    return (
        f'<div class="lb-root" data-lobby-page="single" data-cid="{ui.esc(cid)}" data-me="{ui.esc(me)}">'
        f'<div class="grid-2">{left_card}{right_card}</div>'
        f'{foot_bar}'
        f'{dialog}'
        '</div>'
    )


def render(cid: str) -> str:
    """Render the Lobby tab for one codebase (/c/<cid>/lobby)."""
    try:
        view = sync.view(cid)
    except Exception:
        view = {}
    if not isinstance(view, dict):
        view = {}

    name = str(view.get("name") or cid)
    head = ui.page_head(cid, "lobby")
    if view.get("joined"):
        content = head + _render_joined(cid, view)
    else:
        content = head + _render_not_joined(cid, view)
    return ui.shell(f"{name} · Lobby", content, active_id=cid, extra_css=CSS, scripts=("lobby.js",))
