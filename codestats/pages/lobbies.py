"""All Lobbies page (/lobbies): merged messages and grouped loose ends (PAGES 17, LOBBY 8, R2, R28, R35, R36).

Approved W42 details (R0b, R36):
- When not joined anywhere, lists joinable codebases by checking store.load_cards() + sync.view(cid)
  (zero gh calls per R2).
- When joined, polls /api/lobbies every 20 s via lobby.js, marks visible joined lobbies read via
  /api/lobby/read, and shows each lobby's Open pull requests under its loose-ends group.
"""
from __future__ import annotations

from urllib.parse import quote

from codestats import store, ui
from codestats.lobby import sync
from codestats.pages import lobby as lobby_page

CSS = lobby_page.CSS


def _active_joined_lobbies() -> list[dict]:
    """Return joined lobby views filtered to codebases still in recent.json (R28)."""
    try:
        raw = sync.view_all()
    except Exception:
        raw = {}
    items = raw.get("lobbies") if isinstance(raw, dict) and isinstance(raw.get("lobbies"), list) else []
    recent_cids = {c.get("cid") for c in store.load_cards() if isinstance(c, dict) and c.get("cid")}
    out = [
        v for v in items
        if isinstance(v, dict) and v.get("joined") and (not recent_cids or v.get("cid") in recent_cids)
    ]
    out.sort(key=lambda v: (str(v.get("name") or "").lower(), str(v.get("cid") or "")))
    return out


def _render_not_joined_anywhere() -> str:
    joinable: list[tuple[str, str, str]] = []
    for card in store.load_cards():
        cid = str(card.get("cid") or "")
        if not cid:
            continue
        try:
            v = sync.view(cid)
        except Exception:
            continue
        if isinstance(v, dict) and v.get("can_join"):
            name = str(v.get("name") or card.get("name") or cid)
            repo = str(v.get("repo") or "")
            joinable.append((cid, name, repo))
    joinable.sort(key=lambda item: (item[1].lower(), item[0]))

    if joinable:
        rows = "".join(
            f'<a class="lb-join-item" href="/c/{quote(cid, safe="")}/lobby">'
            f'<span class="lb-join-item-name">{ui.esc(name)}</span>'
            f'<span class="lb-join-item-repo mono">{ui.esc(repo)}</span>'
            f'</a>'
            for cid, name, repo in joinable
        )
        list_html = ui.scroll_list(f'<div class="lb-join-list">{rows}</div>', 160)
    else:
        list_html = ui.empty(
            "No scanned codebases with a GitHub origin yet. Scan a GitHub repository and open its Lobby tab to join.",
            160,
        )

    inner = (
        '<div class="lb-intro">'
        '<p class="lb-lead">'
        'Shared lobbies put one message board and everyone’s loose ends on a single GitHub issue per repository. '
        'You have not joined any lobbies yet. Pick a codebase below to open its Lobby tab.'
        '</p>'
        f'{lobby_page.render_explain_boxes()}'
        '<div class="lb-section-title">Codebases that can join</div>'
        f'{list_html}'
        '</div>'
    )
    return (
        '<div class="lb-root" data-lobby-page="empty">'
        f'{ui.card("Shared lobbies", inner, height=560)}'
        '</div>'
    )


def _render_lobby_group(view: dict) -> str:
    cid = str(view.get("cid") or "")
    name = str(view.get("name") or cid)
    repo = str(view.get("repo") or "")
    fetched_ts = view.get("fetched_ts")
    fetched_attr = "" if fetched_ts is None else str(fetched_ts)
    error = str(view.get("error") or "")
    members = view.get("members") if isinstance(view.get("members"), list) else []
    prs = view.get("prs") if isinstance(view.get("prs"), list) else []

    members_sorted = sorted(
        (m for m in members if isinstance(m, dict)),
        key=lambda m: str(m.get("login") or "").lower(),
    )
    if members_sorted:
        members_html = "".join(lobby_page.render_member_block(m) for m in members_sorted)
    else:
        members_html = '<div class="muted small">No member statuses published yet.</div>'

    href = f"/c/{quote(cid, safe='')}/lobby"
    err_html = f'<div class="lb-group-err" title="{ui.esc(error)}">{ui.esc(error)}</div>' if error else ""

    return (
        f'<section class="lb-group" data-lobby-group="{ui.esc(cid)}">'
        '<div class="lb-group-head">'
        f'<a class="lb-group-name" href="{href}">{ui.esc(name)}</a>'
        f'<span class="mono muted small">{ui.esc(repo)}</span>'
        f'<span class="muted small" style="margin-left:auto" data-ts="{ui.esc(fetched_attr)}">'
        f'refreshed {ui.esc(ui.rel_time(fetched_ts))}</span>'
        '</div>'
        f'{err_html}'
        f'<div class="lb-members">{members_html}</div>'
        f'{lobby_page.render_prs_section(prs)}'
        '</section>'
    )


def _render_joined_all(lobbies: list[dict]) -> str:
    merged: list[tuple[float, str, int, str, str, dict]] = []
    options: list[str] = []
    unread_cids: list[str] = []

    for v in lobbies:
        cid = str(v.get("cid") or "")
        name = str(v.get("name") or cid)
        options.append(f'<option value="{ui.esc(cid)}">{ui.esc(name)}</option>')
        if int(v.get("unread") or 0) > 0:
            unread_cids.append(cid)
        msgs = v.get("messages") if isinstance(v.get("messages"), list) else []
        for m in msgs:
            if not isinstance(m, dict):
                continue
            ts = float(m.get("ts") or 0.0)
            mid = int(m.get("id") or 0) if isinstance(m.get("id"), int) else 0
            merged.append((ts, cid, mid, cid, name, m))

    merged.sort(key=lambda item: (item[0], item[1], item[2]))
    if merged:
        msgs_html = "".join(
            lobby_page.render_message_html(m, codebase_tag=(cid, name), msg_cid=cid)
            for _, _, _, cid, name, m in merged
        )
    else:
        msgs_html = '<div class="lb-empty muted" data-lobby-empty>No messages in any joined lobby yet.</div>'

    left_body = (
        f'<div class="lb-msgs" data-lobby-all-msgs style="height:600px">{msgs_html}</div>'
        '<form class="lb-compose lb-compose-all" data-lobby-post-form>'
        f'<select name="id" class="lb-cb-select" aria-label="Choose codebase">{"".join(options)}</select>'
        '<div class="lb-compose-row">'
        '<textarea name="text" class="lb-input" rows="2" maxlength="4000" '
        'placeholder="Write a message…" aria-label="Lobby message"></textarea>'
        '<button type="submit" class="btn lb-post-btn">Post</button>'
        '</div>'
        '</form>'
    )
    left_card = ui.card("All messages", left_body, sub="Newest at the bottom", cls="lb-card", height=824)

    groups_html = "".join(_render_lobby_group(v) for v in lobbies)
    right_body = f'<div class="lb-loose-body" data-lobby-all-loose>{groups_html}</div>'
    right_card = ui.card(
        "All loose ends",
        right_body,
        sub=f"{len(lobbies)} {'lobby' if len(lobbies) == 1 else 'lobbies'}",
        cls="lb-card",
        height=824,
    )

    unread_attr = ",".join(unread_cids)
    return (
        f'<div class="lb-root" data-lobby-page="all" data-unread-cids="{ui.esc(unread_attr)}">'
        f'<div class="grid-2">{left_card}{right_card}</div>'
        '</div>'
    )


def render() -> str:
    """Render the all-lobbies overview page (/lobbies)."""
    lobbies = _active_joined_lobbies()
    count_label = (
        f"{len(lobbies)} joined {'lobby' if len(lobbies) == 1 else 'lobbies'}"
        if lobbies
        else "No lobbies joined yet"
    )
    head = f'<div class="head"><div><h1>Lobbies</h1><div class="meta">{ui.esc(count_label)}</div></div></div>'
    body = head + (_render_joined_all(lobbies) if lobbies else _render_not_joined_anywhere())
    return ui.shell("Lobbies", body, active_id="lobbies", extra_css=CSS, scripts=("lobby.js",))
