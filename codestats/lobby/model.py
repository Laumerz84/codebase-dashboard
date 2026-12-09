"""Lobby status and message model (LOBBY 2, 4, 5; RULINGS R0b, R33, R34, R38).

Approved rules (R34 / W22.md):
- String caps (W22-4): login max 100 chars; branch, branches[i][0], worktrees[i] max 200 chars;
  unpushed commit subject max 100 chars; message text max 4,000 chars.
- List caps (LOBBY 4): unpushed max 10, branches max 10 (only not_in_default > 0), worktrees max 10.
- Comments starting with STATUS_MARKER that fail validation return None, never ("message", ...) (W22-10).
- Message ts is parsed from created_at to Unix seconds; detached-HEAD worktrees (branch == "")
  appear as "detached" in worktrees (W22-11).
- parse_comment rejects negative dirty/ahead, filters branches with not_in_default <= 0, and
  rejects bool values for int/float fields (W22-12).
- Outbound unpushed subjects are checked with codestats.config.has_secret before cutting to 100 chars
  and replaced with "[removed]" on match (LOBBY 4, R38).
"""
from __future__ import annotations

import json
import math
import re
import time
from datetime import datetime, timezone

from codestats.config import has_secret

LOBBY_TITLE = "Codestats lobby"
LOBBY_MARKER = "<!-- codestats-lobby v1 -->"
LOBBY_BODY = (
    f"{LOBBY_MARKER}\n"
    "This issue is the shared Codestats lobby for this repository.\n"
    "Team messages and each member's loose-ends summary are kept here as comments.\n"
)
STATUS_MARKER = "<!-- codestats-status v1 -->"

ALLOWED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})

MAX_LOGIN = 100
MAX_BRANCH = 200
MAX_SUBJECT = 100
MAX_MESSAGE = 4000
MAX_LIST = 10

_JSON_FENCE_RE = re.compile(r"```json[ \t]*\n(.*?)\n```", re.DOTALL | re.IGNORECASE)


def _is_int(val: object) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_num(val: object) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _parse_ts(val: object) -> float:
    if _is_num(val):
        return float(val)  # type: ignore[arg-type]
    if isinstance(val, str):
        s = val.strip()
        if s:
            try:
                if s.endswith("Z"):
                    s = s[:-1] + "+00:00"
                dt = datetime.fromisoformat(s)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.timestamp()
            except ValueError:
                return 0.0
    return 0.0


def allowed(c: dict) -> bool:
    """Return True when the GitHub comment author is an OWNER, MEMBER, or COLLABORATOR."""
    return isinstance(c, dict) and c.get("author_association") in ALLOWED_ASSOCIATIONS


def pick_lobby_issue(issues: list[dict]) -> int | None:
    """Return the lowest open issue number matching LOBBY_TITLE and starting with LOBBY_MARKER."""
    if not isinstance(issues, list):
        return None
    best: int | None = None
    for it in issues:
        if not isinstance(it, dict):
            continue
        if "pull_request" in it:
            continue
        if it.get("state", "open") != "open":
            continue
        if it.get("title") != LOBBY_TITLE:
            continue
        body = it.get("body")
        if not isinstance(body, str) or not body.startswith(LOBBY_MARKER):
            continue
        num = it.get("number")
        if _is_int(num) and num > 0:
            if best is None or num < best:
                best = int(num)
    return best


def build_status(core: dict | None, login: str, active: bool) -> dict:
    """Build the shareable loose-ends status dict from a saved core scan."""
    g = core.get("git") if isinstance(core, dict) and isinstance(core.get("git"), dict) else {}

    raw_branch = g.get("branch")
    branch = str(raw_branch)[:MAX_BRANCH] if isinstance(raw_branch, str) else ""

    raw_ahead = g.get("ahead")
    ahead = int(raw_ahead) if _is_int(raw_ahead) and raw_ahead >= 0 else None

    raw_dirty = g.get("dirty")
    dirty = int(raw_dirty) if _is_int(raw_dirty) and raw_dirty >= 0 else 0

    unpushed: list[str] = []
    for item in (g.get("unpushed") or []):
        if len(unpushed) >= MAX_LIST:
            break
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        subj = str(item[1]).replace("\r", " ").replace("\n", " ")
        if has_secret(subj):
            unpushed.append("[removed]")
        else:
            unpushed.append(subj[:MAX_SUBJECT])

    branches: list[list] = []
    for item in (g.get("branches") or []):
        if len(branches) >= MAX_LIST:
            break
        if not isinstance(item, (list, tuple)) or len(item) < 6:
            continue
        bname, not_in_default = item[0], item[5]
        if isinstance(bname, str) and _is_int(not_in_default) and not_in_default > 0:
            branches.append([bname[:MAX_BRANCH], int(not_in_default)])

    worktrees: list[str] = []
    for item in (g.get("worktrees") or []):
        if len(worktrees) >= MAX_LIST:
            break
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        wbranch = str(item[1] or "").strip() or "detached"
        worktrees.append(wbranch[:MAX_BRANCH])

    return {
        "v": 1,
        "login": str(login or "")[:MAX_LOGIN],
        "at": int(time.time()),
        "branch": branch,
        "ahead": ahead,
        "dirty": dirty,
        "unpushed": unpushed,
        "branches": branches,
        "worktrees": worktrees,
        "active": bool(active),
    }


def encode_status(status: dict) -> str:
    """Format a status dict as a GitHub status comment body (LOBBY 2)."""
    login = str(status.get("login") or "").replace("\r", "").replace("\n", "")
    payload = json.dumps(status, indent=2, ensure_ascii=False)
    return (
        f"{STATUS_MARKER}\n"
        f"Loose ends of @{login}'s working copy, kept up to date by Codestats.\n\n"
        f"```json\n{payload}\n```\n"
    )


def _validate_status(raw: object, author: str) -> dict | None:
    if not isinstance(raw, dict):
        return None

    v = raw.get("v")
    if not (_is_int(v) and v == 1):
        return None

    login = raw.get("login")
    if not isinstance(login, str) or not login or login != author:
        return None

    at = raw.get("at")
    if not (_is_num(at) and at >= 0):
        return None

    branch = raw.get("branch")
    if not isinstance(branch, str):
        return None

    ahead = raw.get("ahead")
    if ahead is not None and not (_is_int(ahead) and ahead >= 0):
        return None

    dirty = raw.get("dirty")
    if not (_is_int(dirty) and dirty >= 0):
        return None

    raw_unpushed = raw.get("unpushed")
    if not isinstance(raw_unpushed, list) or not all(isinstance(s, str) for s in raw_unpushed):
        return None
    unpushed = [s[:MAX_SUBJECT] for s in raw_unpushed[:MAX_LIST]]

    raw_branches = raw.get("branches")
    if not isinstance(raw_branches, list):
        return None
    branches: list[list] = []
    for item in raw_branches:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            return None
        bname, count = item[0], item[1]
        if not isinstance(bname, str) or not _is_int(count):
            return None
        if count > 0 and len(branches) < MAX_LIST:
            branches.append([bname[:MAX_BRANCH], int(count)])

    raw_worktrees = raw.get("worktrees")
    if not isinstance(raw_worktrees, list) or not all(isinstance(s, str) for s in raw_worktrees):
        return None
    worktrees = [s[:MAX_BRANCH] for s in raw_worktrees[:MAX_LIST]]

    active = raw.get("active")
    if not isinstance(active, bool):
        return None

    return {
        "v": 1,
        "login": login[:MAX_LOGIN],
        "at": at,
        "branch": branch[:MAX_BRANCH],
        "ahead": ahead,
        "dirty": int(dirty),
        "unpushed": unpushed,
        "branches": branches,
        "worktrees": worktrees,
        "active": active,
    }


def parse_comment(c: dict) -> tuple[str, dict] | None:
    """Parse an untrusted GitHub issue comment into ('status', dict), ('message', dict), or None."""
    if not allowed(c):
        return None

    user = c.get("user")
    author = user.get("login") if isinstance(user, dict) else None
    if not isinstance(author, str) or not author:
        return None

    raw_body = c.get("body")
    if raw_body is None:
        raw_body = ""
    if not isinstance(raw_body, str):
        return None

    norm_body = raw_body.replace("\r\n", "\n").replace("\r", "\n")

    if norm_body.startswith(STATUS_MARKER):
        m = _JSON_FENCE_RE.search(norm_body)
        if not m:
            return None
        try:
            data = json.loads(m.group(1))
        except ValueError:
            return None
        clean = _validate_status(data, author)
        if clean is None:
            return None
        return ("status", clean)

    cid = c.get("id")
    if not _is_int(cid):
        return None
    return (
        "message",
        {
            "id": int(cid),
            "login": author[:MAX_LOGIN],
            "ts": _parse_ts(c.get("created_at")),
            "text": norm_body[:MAX_MESSAGE],
        },
    )
