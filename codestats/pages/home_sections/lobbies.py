"""Home page Lobbies section (PAGES 3.3, LOBBY 6, R2, R4, R24, R28, W25-13).

Approved rules (R0b, R2, R24, R28, W25):
- Renders the inner body of the compact 108 px Lobbies card drawn by pages/home.py
  (which places the "All lobbies" link to /lobbies in the card header).
- Reads saved lobby data only via lobby.sync.view_all() (never calls gh).
- Skips cids that are not in the recent list (cards) per R28.
- Shows one row per joined lobby (sorted by codebase name): codebase, unread count,
  and last message time; clicking a row goes to /c/<cid>/lobby.
- Empty state text matches PAGES 3.3 exactly.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from codestats import ui
from codestats.lobby import sync as lobby_sync

CSS = """
.home-lobbies .empty-box {
  flex: 1 1 auto;
  padding: 4px 6px;
  font-size: 12px;
  line-height: 1.35;
}
.hlb-list {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.hlb-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 8px;
  height: 28px;
  padding: 0 6px;
  border-bottom: 1px solid var(--line);
  border-radius: 6px;
  font-size: 12.5px;
  color: var(--fg);
  min-width: 0;
  flex: none;
}
.hlb-row:last-child {
  border-bottom: 0;
}
.hlb-row:hover {
  background: var(--soft);
}
.hlb-name {
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.hlb-unread {
  display: inline-flex;
  align-items: center;
  padding: 1px 7px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
  background: var(--soft);
  color: var(--muted);
}
.hlb-unread.has-unread {
  background: var(--accent-soft);
  color: var(--accent);
}
.hlb-time {
  font-size: 11.5px;
  color: var(--muted);
  white-space: nowrap;
  text-align: right;
  max-width: 88px;
  overflow: hidden;
  text-overflow: ellipsis;
}
"""

_EMPTY_TEXT = "No lobbies joined. Open a codebase's Lobby tab to join one."


def _last_message_ts(messages: Any) -> float | None:
    if not isinstance(messages, list):
        return None
    best: float | None = None
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        ts = msg.get("ts")
        if isinstance(ts, (int, float)) and not isinstance(ts, bool) and ts > 0:
            val = float(ts)
            if best is None or val > best:
                best = val
    return best


def render(cards: list[dict[str, Any]], since_ts: float) -> str:
    """Render inner HTML for the Home page Lobbies card."""
    del since_ts
    card_names: dict[str, str] = {}
    for c in cards or []:
        if isinstance(c, dict):
            cid = str(c.get("cid") or "").strip()
            if cid:
                card_names[cid] = str(c.get("name") or cid)

    lobbies: list[dict[str, Any]] = []
    try:
        res = lobby_sync.view_all()
        if isinstance(res, dict) and isinstance(res.get("lobbies"), list):
            for v in res["lobbies"]:
                if not isinstance(v, dict):
                    continue
                cid = str(v.get("cid") or "").strip()
                if not cid or cid not in card_names:
                    continue
                if not v.get("joined", True):
                    continue
                lobbies.append(v)
    except Exception:
        lobbies = []

    if not lobbies:
        return ui.empty(_EMPTY_TEXT)

    lobbies.sort(
        key=lambda v: (
            str(v.get("name") or card_names.get(str(v.get("cid") or ""), "")).lower(),
            str(v.get("cid") or ""),
        )
    )

    parts: list[str] = []
    for v in lobbies:
        cid = str(v.get("cid") or "")
        name = str(v.get("name") or card_names.get(cid, cid))
        try:
            unread = max(0, int(v.get("unread") or 0))
        except (TypeError, ValueError):
            unread = 0
        last_ts = _last_message_ts(v.get("messages"))
        last_str = ui.rel_time(last_ts)
        unread_cls = "hlb-unread has-unread num" if unread > 0 else "hlb-unread num"
        unread_label = f"{unread:,} unread"
        href = f"/c/{quote(cid, safe='')}/lobby"
        parts.append(
            f'<a class="hlb-row" href="{href}" title="{ui.esc(name)}">'
            f'<span class="hlb-name">{ui.esc(name)}</span>'
            f'<span class="{unread_cls}">{ui.esc(unread_label)}</span>'
            f'<span class="hlb-time num">{ui.esc(last_str)}</span>'
            f"</a>"
        )
    return f'<div class="hlb-list">{"".join(parts)}</div>'
