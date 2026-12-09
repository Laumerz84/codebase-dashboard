"""GitHub CLI wrapper for shared lobbies (LOBBY 3, 5; RULINGS R0b, R2, R33, R34).

Approved rules (R33, R34 / W22.md):
- me() caches only non-None logins, keyed by (tuple(command()), os.environ.get("FAKE_GH_LOGIN", ""))
  so in-process multi-login tests switch cleanly and post-startup sign-in is picked up (W22-6).
- api() parses the HTTP status line from stdout even when gh exits non-zero (HTTP 304/404/410)
  and returns (204, None, etag) on 204 No Content (W22-5 / R33).
- repo_of(core) accepts https://github.com/o/n(.git), git@github.com:o/n(.git),
  ssh://git@github.com/o/n(.git), optional trailing '/', and requires [A-Za-z0-9._-]+
  (excluding '.' and '..') for owner and name (W22-13 / R34).
- find_lobby, find_or_create_lobby, and list_comments (pages 1..5 of 100, etag on page 1) per R33.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from typing import Any

from codestats.lobby.model import LOBBY_BODY, LOBBY_TITLE, pick_lobby_issue

_ME_LOCK = threading.Lock()
_ME_CACHE: dict[tuple[tuple[str, ...], str], str] = {}

_HTTP_STATUS_RE = re.compile(r"^HTTP/\S+\s+(\d{3})\b")
_HTTPS_SSH_RE = re.compile(
    r"^(?:https?|ssh)://(?:[^/@\s]+@)?github\.com(?::\d+)?/([^/\s]+)/([^/\s]+?)/?$",
    re.IGNORECASE,
)
_SCP_SSH_RE = re.compile(
    r"^(?:[^/@:\s]+@)?github\.com:([^/\s]+)/([^/\s]+?)/?$",
    re.IGNORECASE,
)
_SEG_RE = re.compile(r"^[A-Za-z0-9._-]+$")

_ISSUES_DISABLED_MSG = "Issues are turned off for this repository."


def command() -> list[str]:
    """Return the gh command list from CODESTATS_GH (JSON list) when set, else ['gh']."""
    raw = os.environ.get("CODESTATS_GH", "").strip()
    if not raw:
        return ["gh"]
    try:
        parsed = json.loads(raw)
    except ValueError:
        return []
    if isinstance(parsed, list) and parsed and all(isinstance(x, str) and x for x in parsed):
        return list(parsed)
    return []


def _parse_http_output(stdout: str, sent_etag: str | None) -> tuple[int, Any, str | None] | None:
    """Parse HTTP response(s) emitted by `gh api -i`. Returns None if stdout is not an HTTP response."""
    text = stdout
    if not text or not _HTTP_STATUS_RE.match(text):
        return None

    while True:
        # Split headers from body on CRLFCRLF or LFLF
        sep_idx = text.find("\r\n\r\n")
        sep_len = 4
        lf_idx = text.find("\n\n")
        if lf_idx != -1 and (sep_idx == -1 or lf_idx < sep_idx):
            sep_idx = lf_idx
            sep_len = 2

        if sep_idx == -1:
            header_block = text
            body_text = ""
        else:
            header_block = text[:sep_idx]
            body_text = text[sep_idx + sep_len :]

        lines = header_block.replace("\r\n", "\n").split("\n")
        m = _HTTP_STATUS_RE.match(lines[0]) if lines else None
        if not m:
            return None
        status = int(m.group(1))

        # Skip intermediate 1xx or CONNECT proxy header blocks when another HTTP response follows
        if (100 <= status < 200 or status == 200) and _HTTP_STATUS_RE.match(body_text):
            text = body_text
            continue

        headers: dict[str, str] = {}
        for ln in lines[1:]:
            k, sep, v = ln.partition(":")
            if sep:
                headers[k.strip().lower()] = v.strip()

        resp_etag = headers.get("etag")
        if status == 304:
            return (304, None, resp_etag or sent_etag)
        if status == 204:
            return (204, None, resp_etag)

        stripped = body_text.strip()
        if not stripped:
            return (status, None, resp_etag)
        try:
            data = json.loads(stripped)
        except ValueError:
            data = {"message": stripped}
        return (status, data, resp_etag)


def api(
    method: str,
    path: str,
    body: Any = None,
    etag: str | None = None,
) -> tuple[int, Any, str | None]:
    """Invoke `gh api` with -i and return (status, data, etag). Never raises."""
    cmd = command()
    if not cmd:
        return (0, {"message": "Invalid CODESTATS_GH setting."}, None)

    args = [*cmd, "api", "--method", str(method).upper(), str(path), "-i"]
    if etag:
        args.extend(["-H", f"If-None-Match: {etag}"])

    stdin_text: str | None = None
    if body is not None:
        args.extend(["--input", "-"])
        try:
            stdin_text = json.dumps(body)
        except (TypeError, ValueError) as ex:
            return (0, {"message": f"Invalid JSON body: {ex}"}, None)

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        r = subprocess.run(
            args,
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=flags,
        )
    except subprocess.TimeoutExpired:
        return (0, {"message": "GitHub request timed out."}, None)
    except OSError as ex:
        return (0, {"message": str(ex)}, None)

    parsed = _parse_http_output(r.stdout or "", etag)
    if parsed is not None:
        return parsed

    msg = (r.stderr or r.stdout or f"gh exited with status {r.returncode}").strip()
    return (0, {"message": msg}, None)


def me() -> str | None:
    """Return the signed-in GitHub login via GET /user, cached per (command, FAKE_GH_LOGIN)."""
    cmd = command()
    if not cmd:
        return None
    cache_key = (tuple(cmd), os.environ.get("FAKE_GH_LOGIN", ""))
    with _ME_LOCK:
        cached = _ME_CACHE.get(cache_key)
    if cached is not None:
        return cached

    status, data, _ = api("GET", "/user")
    if status == 200 and isinstance(data, dict):
        login = data.get("login")
        if isinstance(login, str) and login.strip():
            clean = login.strip()
            with _ME_LOCK:
                _ME_CACHE[cache_key] = clean
            return clean
    return None


def repo_of(core: dict | None) -> tuple[str, str] | None:
    """Extract (owner, name) from core['git']['origin'] when it points to github.com."""
    if not isinstance(core, dict):
        return None
    git_info = core.get("git")
    if not isinstance(git_info, dict):
        return None
    origin = git_info.get("origin")
    if not isinstance(origin, str):
        return None
    url = origin.strip()
    if not url:
        return None

    m = _HTTPS_SSH_RE.match(url) or _SCP_SSH_RE.match(url)
    if not m:
        return None

    owner, name = m.group(1), m.group(2)
    if name.lower().endswith(".git"):
        name = name[:-4]
    if not owner or not name or owner in (".", "..") or name in (".", ".."):
        return None
    if not _SEG_RE.match(owner) or not _SEG_RE.match(name):
        return None
    return (owner, name)


def find_lobby(owner: str, name: str) -> tuple[int | None, str | None]:
    """Find the existing Codestats lobby issue number for owner/name."""
    status, data, _ = api("GET", f"/repos/{owner}/{name}/issues?state=open&per_page=100")
    if status in (404, 410):
        return (None, _ISSUES_DISABLED_MSG)
    if status != 200 or not isinstance(data, list):
        msg = data.get("message") if isinstance(data, dict) else None
        return (None, str(msg or f"GitHub request failed (HTTP {status})."))
    return (pick_lobby_issue(data), None)


def find_or_create_lobby(owner: str, name: str) -> tuple[int | None, str | None]:
    """Find the Codestats lobby issue for owner/name, or create it if none exists."""
    num, err = find_lobby(owner, name)
    if err is not None:
        return (None, err)
    if num is not None:
        return (num, None)

    status, data, _ = api(
        "POST",
        f"/repos/{owner}/{name}/issues",
        body={"title": LOBBY_TITLE, "body": LOBBY_BODY},
    )
    if status in (404, 410):
        return (None, _ISSUES_DISABLED_MSG)
    if status in (200, 201) and isinstance(data, dict):
        created = data.get("number")
        if isinstance(created, int) and not isinstance(created, bool) and created > 0:
            return (created, None)
    msg = data.get("message") if isinstance(data, dict) else None
    return (None, str(msg or f"Could not create lobby issue (HTTP {status})."))


def list_comments(
    owner: str,
    name: str,
    issue: int,
    etag: str | None = None,
) -> tuple[int, list | None, str | None]:
    """Fetch up to 500 comments (pages 1..5 of 100) for a lobby issue; sends etag on page 1."""
    status, data, new_etag = api(
        "GET",
        f"/repos/{owner}/{name}/issues/{issue}/comments?per_page=100",
        etag=etag,
    )
    if status == 304:
        return (304, None, new_etag or etag)
    if status != 200 or not isinstance(data, list):
        return (status, None, None)

    comments: list = list(data)
    if len(data) == 100:
        for page in range(2, 6):
            st_p, data_p, _ = api(
                "GET",
                f"/repos/{owner}/{name}/issues/{issue}/comments?per_page=100&page={page}",
            )
            if st_p != 200 or not isinstance(data_p, list):
                return (st_p, None, None)
            comments.extend(data_p)
            if len(data_p) < 100 or len(comments) >= 500:
                break

    return (200, comments[:500], new_etag)
