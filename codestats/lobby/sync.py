"""Shared GitHub lobby state, syncing, and views (LOBBY 6, R2, R28, R33, R35).

Contract & approved rules (R0b, R2, R33, R35, W23 picks):
- State lives in `<data_dir>/lobby/state.json`: top-level `"me"` (saved GitHub login or None)
  plus per-cid dicts with keys `joined`, `owner`, `name`, `issue`, `status_id`, `status_hash`,
  `status_at`, `last_read_ts`, `etag`, `pulls_etag` (and internal `last_read_id`/`last_read_id_ts`
  for 1-second ISO timestamp tie-breaking).
- Fetched lobby data lives in `<data_dir>/lobby/<cid>.json`: `members`, `messages`, `prs`,
  `fetched_ts`, `error`. All writes are atomic temp-file + os.replace in the same folder.
- `view(cid, *, watching=False)` NEVER calls `gh`. `can_join` is False only when never scanned
  ("Not scanned yet."), not a git repository, or `gh.repo_of(core)` is None. `me` comes from
  saved `state.json["me"]`. `members` sort by `login.lower()`; `messages` sort oldest first
  `(ts, id)` with `mine` computed against `me`.
- `unread` counts messages not written by `me` with `ts > last_read_ts` (or `ts == last_read_ts`
  and `id > last_read_id` when `last_read_id_ts == last_read_ts`). `join()` initializes
  `last_read_ts` from existing messages on the issue (0.0 when none) so immediate posts in the
  same second still count unread.
- `check_me()` calls `gh.me()`, persists `"me"` in `state.json`, and returns `{"ok", "login"}`.
- `join(cid)` validates `core.json` / `is_git` / `repo_of`, calls `gh.me()`, calls
  `gh.find_or_create_lobby`, reuses (PATCHes) any existing own status comment on the issue
  (POSTing only when none exists), saves state, and immediately refreshes comments and PRs.
- Own status is rebuilt from saved `core.json` (never by scanning) with `active` from cached
  `live.snapshot()`. Content hash ignores `at`. Re-published when hash changed and >= 300 s
  since `status_at`, or when >= 1800 s since `status_at`. A PATCH returning 404 falls back to
  a fresh POST.
- `tick(force=False)` refreshes due joined lobbies (`force=True` refreshes all joined lobbies
  immediately). Active poll interval = `CODESTATS_LOBBY_POLL` (positive float, tests only) else
  `settings.load()["lobby_poll_seconds"]` while `/api/lobby` or `/api/lobbies` was requested in
  the last 120 s; otherwise 600 s.
- PRs are fetched via `GET /repos/{o}/{n}/pulls?state=open&per_page=50` with their own
  `pulls_etag`. Untrusted PR strings are length-capped (`title` 200, `login` 100, `branch` 200,
  `url` 500 and restricted to `https://github.com/`). Failures keep last good cached data.
- `start()` runs one daemon thread waking every 1 s (or faster when `CODESTATS_LOBBY_POLL < 1`).
"""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from codestats import live, settings, store
from codestats.lobby import gh, model

_ACTIVE_WATCH_WINDOW = 120.0   # 2 minutes
_IDLE_POLL_SECONDS = 600.0     # 10 minutes
_MIN_CHANGE_PUBLISH = 300.0    # 5 minutes
_MAX_FRESH_PUBLISH = 1800.0    # 30 minutes
_MAX_PRS = 50
_MAX_PR_TITLE = 200
_MAX_PR_LOGIN = 100
_MAX_PR_BRANCH = 200
_MAX_PR_URL = 500
_MAX_ERROR_LEN = 300

_lock = threading.RLock()
_cid_locks_guard = threading.Lock()
_cid_locks: dict[str, threading.Lock] = {}
_tmp_seq = itertools.count()
_last_watching_ts: float = 0.0
_last_refreshed: dict[tuple[str, str], float] = {}
_thread_started = False
_thread_lock = threading.Lock()


def _cid_lock(cid: str) -> threading.Lock:
    with _cid_locks_guard:
        lk = _cid_locks.get(cid)
        if lk is None:
            lk = threading.Lock()
            _cid_locks[cid] = lk
        return lk


def _lobby_dir() -> Path:
    return store.data_dir() / "lobby"


def _state_path() -> Path:
    return _lobby_dir() / "state.json"


def _data_path(cid: str) -> Path:
    return _lobby_dir() / f"{cid}.json"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_json_atomic(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, indent=1, ensure_ascii=False)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.{next(_tmp_seq)}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        for attempt in range(4):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.01 * (attempt + 1))
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _load_state() -> dict[str, Any]:
    raw = _read_json(_state_path())
    if not isinstance(raw, dict):
        return {"me": None}
    out = dict(raw)
    me = out.get("me")
    out["me"] = me if isinstance(me, str) and me.strip() else None
    return out


def _save_state(state: dict[str, Any]) -> None:
    _write_json_atomic(_state_path(), state)


def _load_cached(cid: str) -> dict[str, Any]:
    raw = _read_json(_data_path(cid))
    return raw if isinstance(raw, dict) else {}


def _save_cached(cid: str, doc: dict[str, Any]) -> None:
    _write_json_atomic(_data_path(cid), doc)


def _parse_iso_ts(raw: Any) -> float:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    if not isinstance(raw, str) or not raw.strip():
        return 0.0
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return float(dt.timestamp())
    except ValueError:
        return 0.0


def _err_msg(data: Any, fallback: str) -> str:
    if isinstance(data, dict):
        msg = data.get("message")
        if isinstance(msg, str) and msg.strip():
            return msg.strip()[:_MAX_ERROR_LEN]
    return fallback[:_MAX_ERROR_LEN]


def _status_hash(status: dict[str, Any]) -> str:
    clean = {k: v for k, v in status.items() if k != "at"}
    raw = json.dumps(clean, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _is_active(cid: str) -> bool:
    try:
        snap = live.snapshot()
        if isinstance(snap, dict):
            codebases = snap.get("codebases")
            if isinstance(codebases, dict):
                entry = codebases.get(cid)
                if isinstance(entry, dict):
                    return bool(entry.get("active", False))
    except Exception:
        pass
    return False


def _env_poll_seconds() -> float | None:
    raw = os.environ.get("CODESTATS_LOBBY_POLL", "").strip()
    if raw:
        try:
            val = float(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return None


def _poll_seconds() -> float:
    env_val = _env_poll_seconds()
    if env_val is not None:
        return env_val
    try:
        val = float(settings.load().get("lobby_poll_seconds", 60))
        if val > 0:
            return val
    except Exception:
        pass
    return 60.0


def note_watching() -> None:
    """Record that an API lobby view was just requested (R35)."""
    global _last_watching_ts
    _last_watching_ts = time.monotonic()


def _is_watching() -> bool:
    ts = _last_watching_ts
    return ts > 0.0 and (time.monotonic() - ts) <= _ACTIVE_WATCH_WINDOW


def _parse_comments(comments: list[Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse raw GitHub comment dicts into sorted (members, messages)."""
    members_by_login: dict[str, tuple[tuple[float, int], dict[str, Any]]] = {}
    messages: list[dict[str, Any]] = []

    for c in comments:
        if not isinstance(c, dict):
            continue
        parsed = model.parse_comment(c)
        if parsed is None:
            continue
        kind, payload = parsed
        if kind == "status" and isinstance(payload, dict):
            login = str(payload.get("login") or "").strip()
            if not login:
                continue
            seen_ts = _parse_iso_ts(c.get("updated_at") or c.get("created_at"))
            if seen_ts <= 0.0:
                at_val = payload.get("at")
                seen_ts = float(at_val) if isinstance(at_val, (int, float)) and not isinstance(at_val, bool) else 0.0
            cid_num = c.get("id")
            comment_id = int(cid_num) if isinstance(cid_num, int) and not isinstance(cid_num, bool) else 0
            member = dict(payload)
            member["seen_ts"] = seen_ts
            key = login.lower()
            rank = (seen_ts, comment_id)
            prev = members_by_login.get(key)
            if prev is None or rank >= prev[0]:
                members_by_login[key] = (rank, member)
        elif kind == "message" and isinstance(payload, dict):
            msg_id = payload.get("id")
            login = str(payload.get("login") or "")
            ts = payload.get("ts")
            text = str(payload.get("text") or "")
            if not isinstance(msg_id, int) or isinstance(msg_id, bool):
                continue
            ts_val = float(ts) if isinstance(ts, (int, float)) and not isinstance(ts, bool) else 0.0
            messages.append({
                "id": msg_id,
                "login": login,
                "ts": ts_val,
                "text": text,
            })

    members = [pair[1] for pair in members_by_login.values()]
    members.sort(key=lambda m: str(m.get("login") or "").lower())
    messages.sort(key=lambda m: (float(m.get("ts") or 0.0), int(m.get("id") or 0)))
    return members, messages


def _find_own_status_comment_id(comments: list[Any], login: str) -> int | None:
    """Return the latest comment id of an existing valid status comment by `login`."""
    target = login.lower()
    best_id: int | None = None
    for c in comments:
        if not isinstance(c, dict):
            continue
        parsed = model.parse_comment(c)
        if parsed is None or parsed[0] != "status":
            continue
        st = parsed[1]
        if not isinstance(st, dict):
            continue
        if str(st.get("login") or "").lower() != target:
            continue
        cid_num = c.get("id")
        if isinstance(cid_num, int) and not isinstance(cid_num, bool):
            if best_id is None or cid_num > best_id:
                best_id = cid_num
    return best_id


def _parse_pulls(raw_pulls: list[Any]) -> list[dict[str, Any]]:
    """Sanitize and cap GitHub PR objects into the LOBBY 6 view shape."""
    out: list[dict[str, Any]] = []
    for pr in raw_pulls[:_MAX_PRS]:
        if not isinstance(pr, dict):
            continue
        num = pr.get("number")
        if not isinstance(num, int) or isinstance(num, bool) or num <= 0:
            continue
        user = pr.get("user")
        login = str(user.get("login") or "").strip()[:_MAX_PR_LOGIN] if isinstance(user, dict) else ""
        head = pr.get("head")
        branch = str(head.get("ref") or "").strip()[:_MAX_PR_BRANCH] if isinstance(head, dict) else ""
        title = str(pr.get("title") or "").strip()[:_MAX_PR_TITLE]
        draft = bool(pr.get("draft", False))
        updated_ts = _parse_iso_ts(pr.get("updated_at") or pr.get("created_at"))
        raw_url = str(pr.get("html_url") or "").strip()
        url = raw_url[:_MAX_PR_URL] if raw_url.startswith("https://github.com/") else ""
        out.append({
            "number": num,
            "title": title,
            "login": login,
            "draft": draft,
            "updated_ts": updated_ts,
            "branch": branch,
            "url": url,
        })
    out.sort(key=lambda p: (-float(p["updated_ts"]), int(p["number"])))
    return out


def _is_unread(msg: dict[str, Any], entry: dict[str, Any]) -> bool:
    last_read_ts = float(entry.get("last_read_ts") or 0.0)
    msg_ts = float(msg.get("ts") or 0.0)
    if msg_ts > last_read_ts:
        return True
    if msg_ts == last_read_ts:
        id_ts = entry.get("last_read_id_ts")
        if isinstance(id_ts, (int, float)) and not isinstance(id_ts, bool) and float(id_ts) == last_read_ts:
            last_read_id = entry.get("last_read_id")
            if isinstance(last_read_id, int) and not isinstance(last_read_id, bool):
                msg_id = msg.get("id")
                if isinstance(msg_id, int) and not isinstance(msg_id, bool):
                    return msg_id > last_read_id
    return False


def _publish_status(
    owner: str,
    repo_name: str,
    issue: int,
    status_id: int | None,
    body: str,
) -> tuple[int | None, str | None]:
    """PATCH existing status comment (falling back to POST on 404) or POST a new one."""
    if status_id is not None:
        code, data, _ = gh.api(
            "PATCH",
            f"/repos/{owner}/{repo_name}/issues/comments/{status_id}",
            body={"body": body},
        )
        if code in (200, 201) and isinstance(data, dict):
            cid_num = data.get("id")
            if isinstance(cid_num, int) and not isinstance(cid_num, bool):
                return cid_num, None
            return status_id, None
        if code != 404:
            return None, _err_msg(data, "Could not update status comment on GitHub.")

    code, data, _ = gh.api(
        "POST",
        f"/repos/{owner}/{repo_name}/issues/{issue}/comments",
        body={"body": body},
    )
    if code in (200, 201) and isinstance(data, dict):
        cid_num = data.get("id")
        if isinstance(cid_num, int) and not isinstance(cid_num, bool):
            return cid_num, None
    return None, _err_msg(data, "Could not publish status comment on GitHub.")


def _refresh_one(cid: str, *, publish_status: bool = True) -> None:
    """Refresh one joined lobby: optionally publish own status, fetch comments & PRs."""
    with _cid_lock(cid):
        _refresh_one_locked(cid, publish_status=publish_status)


def _refresh_one_locked(cid: str, *, publish_status: bool = True) -> None:
    with _lock:
        state = _load_state()
        entry = state.get(cid)
        if not isinstance(entry, dict) or not entry.get("joined"):
            return
        owner = str(entry.get("owner") or "")
        repo_name = str(entry.get("name") or "")
        issue = entry.get("issue")
        if not owner or not repo_name or not isinstance(issue, int) or isinstance(issue, bool):
            return
        login = state.get("me")
        cur_status_id = entry.get("status_id")
        if not isinstance(cur_status_id, int) or isinstance(cur_status_id, bool):
            cur_status_id = None
        cur_status_hash = entry.get("status_hash")
        cur_status_at = float(entry.get("status_at") or 0.0)
        cur_etag = entry.get("etag") if isinstance(entry.get("etag"), str) else None
        cur_pulls_etag = entry.get("pulls_etag") if isinstance(entry.get("pulls_etag"), str) else None

    cached = _load_cached(cid)
    errors: list[str] = []
    now = time.time()

    new_status_id = cur_status_id
    new_status_hash = cur_status_hash
    new_status_at = cur_status_at
    status_changed = False

    # 1. Rebuild and publish own status if due (never by scanning)
    if publish_status:
        core = store.load_scan(cid)
        if isinstance(core, dict):
            if not login:
                login = gh.me()
            if login:
                active = _is_active(cid)
                st_dict = model.build_status(core, login, active)
                h = _status_hash(st_dict)
                elapsed = now - cur_status_at
                need_publish = (
                    cur_status_id is None
                    or (h != cur_status_hash and elapsed >= _MIN_CHANGE_PUBLISH)
                    or elapsed >= _MAX_FRESH_PUBLISH
                )
                if need_publish:
                    body = model.encode_status(st_dict)
                    pub_id, pub_err = _publish_status(owner, repo_name, issue, cur_status_id, body)
                    if pub_id is not None:
                        new_status_id = pub_id
                        new_status_hash = h
                        new_status_at = time.time()
                        status_changed = True
                    elif pub_err:
                        errors.append(pub_err)

    # 2. Fetch comments with saved ETag (pages 1..5 handled by gh.list_comments)
    c_status, raw_comments, new_etag = gh.list_comments(owner, repo_name, issue, etag=cur_etag)
    members = cached.get("members") if isinstance(cached.get("members"), list) else []
    messages = cached.get("messages") if isinstance(cached.get("messages"), list) else []
    saved_etag = cur_etag

    if c_status == 200 and isinstance(raw_comments, list):
        members, messages = _parse_comments(raw_comments)
        if isinstance(new_etag, str) and new_etag:
            saved_etag = new_etag
    elif c_status == 304:
        if isinstance(new_etag, str) and new_etag:
            saved_etag = new_etag
    else:
        errors.append(_err_msg(raw_comments, f"Could not fetch lobby comments (HTTP {c_status})."))

    # 3. Fetch open pull requests with separate pulls_etag
    p_status, raw_pulls, new_pulls_etag = gh.api(
        "GET",
        f"/repos/{owner}/{repo_name}/pulls?state=open&per_page=50",
        etag=cur_pulls_etag,
    )
    prs = cached.get("prs") if isinstance(cached.get("prs"), list) else []
    saved_pulls_etag = cur_pulls_etag

    if p_status == 200 and isinstance(raw_pulls, list):
        prs = _parse_pulls(raw_pulls)
        if isinstance(new_pulls_etag, str) and new_pulls_etag:
            saved_pulls_etag = new_pulls_etag
    elif p_status == 304:
        if isinstance(new_pulls_etag, str) and new_pulls_etag:
            saved_pulls_etag = new_pulls_etag
    else:
        errors.append(_err_msg(raw_pulls, f"Could not fetch pull requests (HTTP {p_status})."))

    # 4. Commit updated state and cached data only if still joined
    with _lock:
        fresh_state = _load_state()
        fresh_entry = fresh_state.get(cid)
        if not isinstance(fresh_entry, dict) or not fresh_entry.get("joined"):
            return
        if fresh_entry.get("issue") != issue:
            return
        if login and not fresh_state.get("me"):
            fresh_state["me"] = login
        if status_changed:
            fresh_entry["status_id"] = new_status_id
            fresh_entry["status_hash"] = new_status_hash
            fresh_entry["status_at"] = new_status_at
        fresh_entry["etag"] = saved_etag
        fresh_entry["pulls_etag"] = saved_pulls_etag
        fresh_state[cid] = fresh_entry
        _save_state(fresh_state)

        prev_fetched = cached.get("fetched_ts")
        fetched_ts = time.time() if not errors else prev_fetched
        error_text = "; ".join(errors)[:_MAX_ERROR_LEN] if errors else None
        _save_cached(
            cid,
            {
                "members": members,
                "messages": messages,
                "prs": prs,
                "fetched_ts": fetched_ts,
                "error": error_text,
            },
        )
        _last_refreshed[(str(store.data_dir()), cid)] = time.monotonic()


def check_me() -> dict[str, Any]:
    """Check GitHub sign-in via gh.me(), persist in state.json, and return {"ok", "login"} (R2)."""
    login = gh.me()
    if isinstance(login, str) and login.strip():
        login = login.strip()
        with _lock:
            state = _load_state()
            state["me"] = login
            _save_state(state)
        return {"ok": True, "login": login}
    with _lock:
        state = _load_state()
        state["me"] = None
        _save_state(state)
    return {"ok": False, "login": None}


def join(cid: str) -> dict[str, Any]:
    """Join the GitHub lobby for `cid`: find/create issue, publish status, refresh."""
    core = store.load_scan(cid)
    if not isinstance(core, dict):
        return {"ok": False, "error": "Not scanned yet."}
    if not core.get("is_git"):
        return {"ok": False, "error": "Not a git repository."}
    repo = gh.repo_of(core)
    if repo is None:
        return {"ok": False, "error": "Origin is not on github.com."}
    owner, repo_name = repo

    login = gh.me()
    if not isinstance(login, str) or not login.strip():
        return {
            "ok": False,
            "error": "GitHub sign-in not found. Run gh auth login in a terminal, then try again.",
        }
    login = login.strip()
    with _lock:
        state = _load_state()
        state["me"] = login
        _save_state(state)

    issue_num, err = gh.find_or_create_lobby(owner, repo_name)
    if issue_num is None:
        return {"ok": False, "error": err or "Could not find or create the lobby issue."}

    # Inspect existing comments to reuse an existing own status comment and seed last_read_ts
    existing_status_id: int | None = None
    last_read_ts = 0.0
    last_read_id = 0
    c_code, existing_comments, _ = gh.list_comments(owner, repo_name, issue_num)
    if c_code == 200 and isinstance(existing_comments, list):
        existing_status_id = _find_own_status_comment_id(existing_comments, login)
        _, existing_messages = _parse_comments(existing_comments)
        if existing_messages:
            last_read_ts = max(float(m["ts"]) for m in existing_messages)
            last_read_id = max(int(m["id"]) for m in existing_messages if float(m["ts"]) == last_read_ts)

    active = _is_active(cid)
    st_dict = model.build_status(core, login, active)
    st_hash = _status_hash(st_dict)
    st_body = model.encode_status(st_dict)

    status_id, pub_err = _publish_status(owner, repo_name, issue_num, existing_status_id, st_body)
    if status_id is None:
        return {"ok": False, "error": pub_err or "Could not publish status to GitHub."}

    now = time.time()
    with _lock:
        state = _load_state()
        state["me"] = login
        state[cid] = {
            "joined": True,
            "owner": owner,
            "name": repo_name,
            "issue": issue_num,
            "status_id": status_id,
            "status_hash": st_hash,
            "status_at": now,
            "last_read_ts": last_read_ts,
            "last_read_id": last_read_id,
            "last_read_id_ts": last_read_ts,
            "etag": None,
            "pulls_etag": None,
        }
        _save_state(state)

    _refresh_one(cid, publish_status=False)
    return {"ok": True, "error": None}


def leave(cid: str, remove_status: bool = False) -> dict[str, Any]:
    """Stop syncing `cid`; optionally delete own status comment on GitHub."""
    owner = repo_name = ""
    status_id: int | None = None
    with _lock:
        state = _load_state()
        entry = state.get(cid)
        if isinstance(entry, dict):
            owner = str(entry.get("owner") or "")
            repo_name = str(entry.get("name") or "")
            sid = entry.get("status_id")
            if isinstance(sid, int) and not isinstance(sid, bool):
                status_id = sid
        if cid in state:
            del state[cid]
            _save_state(state)
        _last_refreshed.pop((str(store.data_dir()), cid), None)

    # Wait for any in-flight refresh of `cid` to finish so zero gh calls occur after leave() returns
    with _cid_lock(cid):
        if remove_status and owner and repo_name and status_id is not None:
            try:
                gh.api("DELETE", f"/repos/{owner}/{repo_name}/issues/comments/{status_id}")
            except Exception:
                pass
        with _lock:
            try:
                _data_path(cid).unlink(missing_ok=True)
            except OSError:
                pass
            _last_refreshed.pop((str(store.data_dir()), cid), None)

    return {"ok": True}


def post(cid: str, text: str) -> dict[str, Any]:
    """Post a message (1..4000 chars after trimming) to the lobby issue and refresh."""
    cleaned = (text or "").strip() if isinstance(text, str) else ""
    if not cleaned:
        return {"ok": False, "error": "Message cannot be empty."}
    if len(cleaned) > 4000:
        return {"ok": False, "error": "Message must be 4,000 characters or fewer."}

    with _lock:
        state = _load_state()
        entry = state.get(cid)
        if not isinstance(entry, dict) or not entry.get("joined"):
            return {"ok": False, "error": "Not joined to this lobby."}
        owner = str(entry.get("owner") or "")
        repo_name = str(entry.get("name") or "")
        issue = entry.get("issue")
        if not owner or not repo_name or not isinstance(issue, int) or isinstance(issue, bool):
            return {"ok": False, "error": "Lobby state is incomplete."}

    code, data, _ = gh.api(
        "POST",
        f"/repos/{owner}/{repo_name}/issues/{issue}/comments",
        body={"body": cleaned},
    )
    if code not in (200, 201):
        return {"ok": False, "error": _err_msg(data, "Could not post message to GitHub.")}

    _refresh_one(cid, publish_status=False)
    return {"ok": True, "error": None}


def mark_read(cid: str) -> None:
    """Mark all currently cached messages in `cid` as read."""
    cached = _load_cached(cid)
    messages = cached.get("messages") if isinstance(cached.get("messages"), list) else []
    with _lock:
        state = _load_state()
        entry = state.get(cid)
        if not isinstance(entry, dict) or not entry.get("joined"):
            return
        if messages:
            max_ts = max(float(m.get("ts") or 0.0) for m in messages if isinstance(m, dict))
            max_id = max(
                (int(m.get("id") or 0) for m in messages if isinstance(m, dict) and float(m.get("ts") or 0.0) == max_ts),
                default=0,
            )
            prev_ts = float(entry.get("last_read_ts") or 0.0)
            if max_ts >= prev_ts:
                entry["last_read_ts"] = max_ts
                entry["last_read_id"] = max_id
                entry["last_read_id_ts"] = max_ts
            state[cid] = entry
            _save_state(state)


def view(cid: str, *, watching: bool = False) -> dict[str, Any]:
    """Return the lobby view dict for `cid` using only saved data; NEVER calls GitHub (R2)."""
    if watching:
        note_watching()

    core = store.load_scan(cid)
    root = store.root_for(cid)
    if isinstance(core, dict) and core.get("name"):
        name = str(core["name"])
    elif root:
        name = Path(root).name or root
    else:
        name = ""

    if not isinstance(core, dict):
        can_join = False
        why_not = "Not scanned yet."
        repo_str = ""
    elif not core.get("is_git"):
        can_join = False
        why_not = "Not a git repository."
        repo_str = ""
    else:
        repo = gh.repo_of(core)
        if repo is None:
            can_join = False
            why_not = "Origin is not on github.com."
            repo_str = ""
        else:
            can_join = True
            why_not = ""
            repo_str = f"{repo[0]}/{repo[1]}"

    with _lock:
        state = _load_state()
        me = state.get("me")
        entry = state.get(cid)
        joined = bool(isinstance(entry, dict) and entry.get("joined"))
        entry_copy = dict(entry) if isinstance(entry, dict) else {}

    if not joined:
        return {
            "cid": cid,
            "name": name,
            "can_join": can_join,
            "why_not": why_not,
            "joined": False,
            "repo": repo_str,
            "issue_url": "",
            "me": me,
            "members": [],
            "messages": [],
            "prs": [],
            "unread": 0,
            "fetched_ts": None,
            "error": None,
        }

    owner = str(entry_copy.get("owner") or "")
    repo_name = str(entry_copy.get("name") or "")
    issue = entry_copy.get("issue")
    if owner and repo_name:
        repo_str = f"{owner}/{repo_name}"
    issue_url = (
        f"https://github.com/{owner}/{repo_name}/issues/{issue}"
        if owner and repo_name and isinstance(issue, int) and not isinstance(issue, bool)
        else ""
    )

    cached = _load_cached(cid)
    members_raw = cached.get("members") if isinstance(cached.get("members"), list) else []
    members = sorted(
        (dict(m) for m in members_raw if isinstance(m, dict)),
        key=lambda m: str(m.get("login") or "").lower(),
    )

    raw_msgs = cached.get("messages") if isinstance(cached.get("messages"), list) else []
    me_low = me.lower() if isinstance(me, str) and me else ""
    messages: list[dict[str, Any]] = []
    unread = 0
    for m in raw_msgs:
        if not isinstance(m, dict):
            continue
        login = str(m.get("login") or "")
        mine = bool(me_low and login.lower() == me_low)
        msg_obj = {
            "id": m.get("id"),
            "login": login,
            "ts": m.get("ts"),
            "text": str(m.get("text") or ""),
            "mine": mine,
        }
        messages.append(msg_obj)
        if not mine and _is_unread(msg_obj, entry_copy):
            unread += 1
    messages.sort(key=lambda m: (float(m.get("ts") or 0.0), int(m.get("id") or 0)))

    prs_raw = cached.get("prs") if isinstance(cached.get("prs"), list) else []
    prs = [dict(p) for p in prs_raw if isinstance(p, dict)]

    return {
        "cid": cid,
        "name": name,
        "can_join": can_join,
        "why_not": why_not,
        "joined": True,
        "repo": repo_str,
        "issue_url": issue_url,
        "me": me,
        "members": members,
        "messages": messages,
        "prs": prs,
        "unread": unread,
        "fetched_ts": cached.get("fetched_ts"),
        "error": cached.get("error"),
    }


def view_all(*, watching: bool = False) -> dict[str, Any]:
    """Return views for all joined lobbies, sorted by codebase name (LOBBY 6)."""
    if watching:
        note_watching()
    with _lock:
        state = _load_state()
        joined_cids = [
            k for k, v in state.items()
            if k != "me" and isinstance(v, dict) and v.get("joined")
        ]
    lobbies = [view(cid) for cid in joined_cids]
    lobbies.sort(key=lambda v: (str(v.get("name") or "").lower(), str(v.get("cid") or "")))
    return {"lobbies": lobbies}


def tick(force: bool = False) -> None:
    """Run one refresh pass over due joined lobbies (`force=True` refreshes all now; R35)."""
    with _lock:
        state = _load_state()
        joined_cids = [
            k for k, v in state.items()
            if k != "me" and isinstance(v, dict) and v.get("joined")
        ]
    if not joined_cids:
        return

    env_poll = _env_poll_seconds()
    if env_poll is not None:
        interval = env_poll
    else:
        interval = _poll_seconds() if _is_watching() else _IDLE_POLL_SECONDS
    data_key = str(store.data_dir())
    now_mono = time.monotonic()

    for cid in joined_cids:
        if not force:
            last = _last_refreshed.get((data_key, cid))
            if last is not None and (now_mono - last) < interval:
                continue
        try:
            _refresh_one(cid, publish_status=True)
        except Exception:
            pass


def _loop() -> None:
    while True:
        try:
            tick(force=False)
        except Exception:
            pass
        poll = _poll_seconds()
        sleep_for = min(1.0, max(0.1, poll / 2.0)) if poll < 1.0 else 1.0
        time.sleep(sleep_for)


def start() -> None:
    """Start the background lobby sync daemon thread once per process (LOBBY 6, R35)."""
    global _thread_started
    with _thread_lock:
        if _thread_started:
            return
        _thread_started = True
    t = threading.Thread(target=_loop, name="codestats-lobby-sync", daemon=True)
    t.start()
