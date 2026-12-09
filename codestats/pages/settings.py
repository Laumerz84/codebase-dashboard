"""Settings page (/settings) (PAGES 18, CONTRACTS 12-14, R2, R10, R25, R26, R29)."""
from __future__ import annotations

import json
from urllib.parse import quote

from codestats import settings, store, ui
from codestats.lobby import sync as lobby_sync

_BRIEF_OPTIONS: tuple[tuple[str, str], ...] = (
    ("auto", "Automatic overnight"),
    ("button", "Only when I press the button"),
    ("off", "Off"),
)

_BRIEF_LABELS: dict[str, str] = {
    "auto": "Automatic overnight",
    "button": "Only when I press the button",
    "off": "Off (nothing sent)",
}

CSS = """
.set-stack{display:flex;flex-direction:column;gap:14px;min-width:0}
.set-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;align-items:stretch}
.set-desc{margin:0 0 12px;color:var(--muted);font-size:12.5px;line-height:1.45;overflow-wrap:anywhere}
.set-form{display:flex;flex-direction:column;gap:10px;margin-top:auto;min-width:0}
.set-row{display:flex;align-items:center;gap:8px;min-width:0}
.set-input{flex:1 1 0;min-width:0;width:100%;max-width:100%}
.set-num{width:120px;max-width:100%;flex:0 1 120px;min-width:0}
.set-unit{color:var(--muted);font-size:12.5px;flex:0 1 auto;white-space:nowrap}
.set-radios{display:flex;flex-direction:column;gap:6px;margin-bottom:2px}
.set-radio{display:flex;align-items:center;gap:8px;font-size:13px;cursor:pointer;min-width:0}
.set-radio input{margin:0;flex:none;accent-color:var(--accent)}
.set-actions{display:flex;align-items:center;justify-content:flex-start;gap:8px;flex-wrap:wrap;margin-top:2px}
.set-summary{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 10px;border:1px solid var(--line);border-radius:10px;background:var(--soft);margin-bottom:10px;flex-wrap:wrap}
.set-summary-label{font-size:12.5px;font-weight:600}
.set-subhead{font-size:11.5px;font-weight:600;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);margin:2px 0 6px}
.set-lobby-row{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 2px;border-bottom:1px solid var(--line);min-width:0;flex-wrap:wrap}
.set-lobby-row:last-child{border-bottom:0}
.set-lobby-info{display:flex;flex-direction:column;gap:2px;min-width:0;flex:1 1 140px}
.set-lobby-name{font-weight:600;font-size:13px;color:var(--accent);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.set-lobby-name:hover{text-decoration:underline}
.set-lobby-repo{font-size:11.5px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.set-leave-form{display:inline-flex;align-items:center;gap:8px;flex:none;flex-wrap:wrap}
.set-chk{display:inline-flex;align-items:center;gap:5px;font-size:12px;color:var(--muted);cursor:pointer;white-space:nowrap}
.set-chk input{margin:0;accent-color:var(--accent)}
.set-gh-box{display:flex;flex-direction:column;gap:8px;padding:12px;border:1px solid var(--line);border-radius:10px;background:var(--soft);margin-bottom:12px;min-width:0}
.set-gh-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
.set-gh-login{font-size:13.5px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%}
.set-code{font-family:var(--mono);font-size:12px;background:var(--card);border:1px solid var(--line);border-radius:5px;padding:1px 6px;color:var(--fg)}
@media (max-width:760px){
  .set-grid{grid-template-columns:minmax(0,1fr)}
}
"""


def _load_settings_safe() -> dict:
    try:
        cfg = settings.load()
        if isinstance(cfg, dict):
            return cfg
    except Exception:
        pass
    return dict(settings.DEFAULTS)


def _load_saved_gh_state() -> tuple[bool, str | None]:
    """Read saved GitHub sign-in state from lobby/state.json without calling gh (R2).

    Returns (was_checked, login_or_None).
    """
    path = store.data_dir() / "lobby" / "state.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, None
    if not isinstance(raw, dict) or "me" not in raw:
        return False, None
    me = raw.get("me")
    if isinstance(me, str) and me.strip():
        return True, me.strip()
    return True, None


def _load_joined_lobbies_safe() -> list[dict]:
    """Return joined lobbies that still belong to the recent list, without calling gh."""
    try:
        data = lobby_sync.view_all()
        items = data.get("lobbies") if isinstance(data, dict) else []
    except Exception:
        return []
    out: list[dict] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("cid") or "")
        if not cid:
            continue
        try:
            if store.root_for(cid) is None:
                continue
        except Exception:
            continue
        out.append(item)
    return out


def _render_editor_card(editor: str) -> str:
    body = (
        '<p class="set-desc">Command run when you press the Editor button on a codebase or file '
        '(resolved on your PATH, e.g. <code class="set-code">code</code>).</p>'
        '<form class="set-form" data-post="/api/settings">'
        '<div class="set-row">'
        f'<input class="set-input mono" type="text" name="editor" value="{ui.esc(editor)}" '
        'placeholder="code" maxlength="200" aria-label="Editor command" required>'
        '<button type="submit" class="btn">Save</button>'
        '</div>'
        '</form>'
    )
    return ui.card("Editor command", body)


def _render_briefings_card(briefs: str) -> str:
    radios: list[str] = []
    for val, label in _BRIEF_OPTIONS:
        checked = " checked" if briefs == val else ""
        radios.append(
            f'<label class="set-radio">'
            f'<input type="radio" name="briefs" value="{ui.esc(val)}"{checked}>'
            f'<span>{ui.esc(label)}</span>'
            f'</label>'
        )
    body = (
        '<p class="set-desc">A briefing sends file names, commit subjects and the README '
        "to Google's model through Antigravity. Code is not sent.</p>"
        '<form class="set-form" data-post="/api/settings" data-reload>'
        f'<div class="set-radios" role="radiogroup" aria-label="Briefings mode">{"".join(radios)}</div>'
        '<div class="set-actions"><button type="submit" class="btn">Save</button></div>'
        '</form>'
    )
    return ui.card("Briefings", body)


def _render_brief_model_card(brief_model: str) -> str:
    body = (
        '<p class="set-desc">Model name passed to Antigravity when writing codebase and weekly briefings.</p>'
        '<form class="set-form" data-post="/api/settings">'
        '<div class="set-row">'
        f'<input class="set-input mono" type="text" name="brief_model" value="{ui.esc(brief_model)}" '
        'placeholder="gemini-4-neon-low" maxlength="200" aria-label="Briefing model" required>'
        '<button type="submit" class="btn">Save</button>'
        '</div>'
        '</form>'
    )
    return ui.card("Briefing model", body)


def _render_lobby_poll_card(poll_seconds: int) -> str:
    body = (
        '<p class="set-desc">How often joined GitHub lobbies check for new messages while a lobby page is open '
        '(30 to 600 seconds).</p>'
        '<form class="set-form" data-post="/api/settings">'
        '<div class="set-row">'
        f'<input class="set-num num" type="number" name="lobby_poll_seconds" value="{ui.esc(poll_seconds)}" '
        'min="30" max="600" step="1" aria-label="Lobby refresh seconds" required>'
        '<span class="set-unit">seconds</span>'
        '<button type="submit" class="btn">Save</button>'
        '</div>'
        '</form>'
    )
    return ui.card("Lobby refresh seconds", body)


def _render_what_leaves_card(briefs: str, lobbies: list[dict]) -> str:
    brief_label = _BRIEF_LABELS.get(briefs, briefs)
    brief_tag_cls = "tag good" if briefs == "off" else "tag warn"

    rows: list[str] = []
    for item in lobbies:
        cid = str(item.get("cid") or "")
        name = str(item.get("name") or cid)
        repo = str(item.get("repo") or "")
        href = f"/c/{quote(cid, safe='')}/lobby"
        rows.append(
            '<div class="set-lobby-row">'
            '<div class="set-lobby-info">'
            f'<a class="set-lobby-name" href="{href}" title="{ui.esc(name)}">{ui.esc(name)}</a>'
            f'<span class="set-lobby-repo mono" title="{ui.esc(repo)}">{ui.esc(repo or "GitHub repository")}</span>'
            '</div>'
            '<form class="set-leave-form" data-post="/api/lobby/leave" data-reload>'
            f'<input type="hidden" name="id" value="{ui.esc(cid)}">'
            '<label class="set-chk">'
            '<input type="checkbox" name="remove" value="1">'
            '<span>Remove status</span>'
            '</label>'
            '<button type="submit" class="btn danger sm">Leave</button>'
            '</form>'
            '</div>'
        )

    if rows:
        lobbies_box = ui.scroll_list(rows, 140)
    else:
        lobbies_box = ui.empty("No lobbies joined. Open a codebase's Lobby tab to join one.", 140)

    body = (
        '<p class="set-desc">Nothing leaves this PC except briefings (when enabled) and GitHub lobbies you join.</p>'
        '<div class="set-summary">'
        '<span class="set-summary-label">Briefings</span>'
        f'<span class="{brief_tag_cls}">{ui.esc(brief_label)}</span>'
        '</div>'
        f'<div class="set-subhead">Joined lobbies ({len(lobbies)})</div>'
        f'{lobbies_box}'
    )
    return ui.card("What leaves this PC", body)


def _render_github_card(was_checked: bool, login: str | None) -> str:
    if login:
        status_html = (
            '<div class="set-gh-row">'
            '<span class="tag good">Signed in</span>'
            f'<span class="set-gh-login mono">@{ui.esc(login)}</span>'
            '</div>'
            '<span class="muted small">Used when you join or post in a GitHub lobby.</span>'
        )
    elif was_checked:
        status_html = (
            '<div class="set-gh-row"><span class="tag warn">Not signed in</span></div>'
            '<span class="muted small">Not signed in: run '
            '<code class="set-code">gh auth login</code> in a terminal</span>'
        )
    else:
        status_html = (
            '<div class="set-gh-row"><span class="tag">Not checked yet</span></div>'
            '<span class="muted small">GitHub is never contacted until you check sign-in or join a lobby. '
            'If not signed in, run <code class="set-code">gh auth login</code> in a terminal.</span>'
        )

    body = (
        '<p class="set-desc">Shared lobbies use the GitHub CLI (<code class="set-code">gh</code>) '
        'already signed in on this PC.</p>'
        f'<div class="set-gh-box">{status_html}</div>'
        '<div class="set-actions" style="margin-top:auto">'
        '<button type="button" class="btn ghost" data-post="/api/gh-check" data-reload>'
        f'{ui.icon("github", 14)}<span>Check GitHub sign-in</span>'
        '</button>'
        '</div>'
    )
    return ui.card("Your GitHub sign-in", body)


def render() -> str:
    """Render the Settings page (/settings) using only saved local state."""
    cfg = _load_settings_safe()
    editor = str(cfg.get("editor") or settings.DEFAULTS["editor"])
    briefs = str(cfg.get("briefs") or settings.DEFAULTS["briefs"])
    if briefs not in settings.VALID_BRIEFS:
        briefs = str(settings.DEFAULTS["briefs"])
    brief_model = str(cfg.get("brief_model") or settings.DEFAULTS["brief_model"])
    try:
        poll_seconds = int(cfg.get("lobby_poll_seconds") or settings.DEFAULTS["lobby_poll_seconds"])
    except (TypeError, ValueError):
        poll_seconds = int(settings.DEFAULTS["lobby_poll_seconds"])

    lobbies = _load_joined_lobbies_safe()
    was_checked, login = _load_saved_gh_state()

    head = (
        '<div class="head">'
        '<div>'
        '<h1>Settings</h1>'
        '<div class="meta">Preferences for opening files, AI briefings, and shared GitHub lobbies.</div>'
        '</div>'
        '</div>'
    )
    settings_grid = (
        '<div class="set-grid">'
        f'{_render_editor_card(editor)}'
        f'{_render_briefings_card(briefs)}'
        f'{_render_brief_model_card(brief_model)}'
        f'{_render_lobby_poll_card(poll_seconds)}'
        '</div>'
    )
    info_grid = (
        '<div class="set-grid">'
        f'{_render_what_leaves_card(briefs, lobbies)}'
        f'{_render_github_card(was_checked, login)}'
        '</div>'
    )
    content = f'{head}<div class="set-stack">{settings_grid}{info_grid}</div>'
    return ui.shell("Settings", content, active_id="settings", extra_css=CSS)
