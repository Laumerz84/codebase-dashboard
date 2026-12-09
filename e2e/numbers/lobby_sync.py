"""Known-numbers test for codestats.lobby.sync (LOBBY 6-7, R2, R33, R35)."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

from make_fixture import commit, new_repo, py, run_git, write
from codestats import store
from codestats.lobby import sync
from codestats.scanner import scan


def _read_calls(gh_dir: Path) -> list[dict]:
    p = gh_dir / "calls.jsonl"
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _setup_data_dir(data_dir: Path, repo_root: Path, core: dict) -> None:
    os.environ["CODESTATS_DATA"] = str(data_dir)
    store.remember(str(repo_root))
    store.save_json(core["id"], "core", core)


def run(eq, tmp: Path) -> None:
    gh_dir = tmp / "fake_gh"
    os.environ["FAKE_GH_DIR"] = str(gh_dir)
    os.environ["FAKE_GH_LOGIN"] = "alice"

    # Build a small git repository with a github.com origin, plus a plain folder and a non-github git repo
    repo = new_repo(tmp / "demo")
    write(repo / "app.py", py(10, ["hello"], 1))
    commit(repo, "c1 initial", datetime.now() - timedelta(days=2))
    run_git(repo, "remote", "add", "origin", "https://github.com/acme/demo.git")

    plain = tmp / "plain"
    write(plain / "main.py", py(4, [], 0))

    local_repo = new_repo(tmp / "localonly")
    write(local_repo / "a.py", py(3, [], 0))
    commit(local_repo, "init", datetime.now() - timedelta(days=1))

    core_demo = scan(repo.resolve())
    core_plain = scan(plain.resolve())
    core_local = scan(local_repo.resolve())
    cid = core_demo["id"]

    alice_data = tmp / "data-alice"
    bob_data = tmp / "data-bob"

    # 1. view(cid) before joining: ZERO gh calls (R2)
    os.environ["CODESTATS_DATA"] = str(alice_data)
    unscanned_cid = store.codebase_id(str(repo.resolve()))
    store.remember(str(repo.resolve()))
    v_unscanned = sync.view(unscanned_cid)
    eq("lobby_sync view unscanned can_join", v_unscanned["can_join"], False)
    eq("lobby_sync view unscanned why_not", v_unscanned["why_not"], "Not scanned yet.")

    store.remember(str(plain.resolve()))
    store.save_json(core_plain["id"], "core", core_plain)
    v_plain = sync.view(core_plain["id"])
    eq("lobby_sync view non-git can_join", v_plain["can_join"], False)

    store.remember(str(local_repo.resolve()))
    store.save_json(core_local["id"], "core", core_local)
    v_local = sync.view(core_local["id"])
    eq("lobby_sync view non-github can_join", v_local["can_join"], False)

    _setup_data_dir(alice_data, repo.resolve(), core_demo)
    v_pre = sync.view(cid)
    eq("lobby_sync view pre-join can_join", v_pre["can_join"], True)
    eq("lobby_sync view pre-join why_not", v_pre["why_not"], "")
    eq("lobby_sync view pre-join repo", v_pre["repo"], "acme/demo")
    eq("lobby_sync view pre-join joined", v_pre["joined"], False)
    eq("lobby_sync view pre-join me", v_pre["me"], None)
    eq("lobby_sync view zero gh calls", len(_read_calls(gh_dir)), 0)

    # 2. check_me() checks gh.me() and persists login in state.json (R2)
    os.environ["FAKE_GH_LOGIN"] = ""
    cm_none = sync.check_me()
    eq("lobby_sync check_me not signed in", cm_none, {"ok": False, "login": None})

    os.environ["FAKE_GH_LOGIN"] = "alice"
    cm_ok = sync.check_me()
    eq("lobby_sync check_me signed in", cm_ok, {"ok": True, "login": "alice"})
    eq("lobby_sync view me after check_me", sync.view(cid)["me"], "alice")

    # 3. Alice joins: creates exactly 1 issue and 1 status comment
    j_alice = sync.join(cid)
    eq("lobby_sync alice join ok", j_alice.get("ok"), True)
    issues_path = gh_dir / "repos" / "acme" / "demo" / "issues.json"
    comments_path = gh_dir / "repos" / "acme" / "demo" / "comments.json"
    issues = _read_json(issues_path, [])
    comments = _read_json(comments_path, [])
    eq("lobby_sync alice join creates 1 issue", len(issues), 1)
    eq("lobby_sync alice join creates 1 comment", len(comments), 1)

    v_alice = sync.view(cid)
    eq("lobby_sync alice view joined", v_alice["joined"], True)
    eq("lobby_sync alice view issue_url", v_alice["issue_url"], "https://github.com/acme/demo/issues/1")
    eq("lobby_sync alice view members logins", [m["login"] for m in v_alice["members"]], ["alice"])
    eq("lobby_sync alice view unread 0", v_alice["unread"], 0)
    eq("lobby_sync alice view error None", v_alice["error"], None)

    # 4. Immediate tick(force=True): 304 leaves saved data alone; unchanged status not re-published inside 5 min
    calls_before_tick = len(_read_calls(gh_dir))
    sync.tick(force=True)
    new_calls = _read_calls(gh_dir)[calls_before_tick:]
    comment_writes = [c for c in new_calls if c["method"] in ("POST", "PATCH") and "comments" in c["path"]]
    comment_gets = [c for c in new_calls if c["method"] == "GET" and "/comments" in c["path"]]
    eq("lobby_sync unchanged status no republish", len(comment_writes), 0)
    eq("lobby_sync 304 on unchanged comments", [c["status"] for c in comment_gets], [304])
    eq("lobby_sync 304 preserves members", [m["login"] for m in sync.view(cid)["members"]], ["alice"])

    # Changed core inside 5 minutes is still NOT re-published
    core_dirty = json.loads(json.dumps(core_demo))
    core_dirty["git"]["dirty"] = 3
    store.save_json(cid, "core", core_dirty)
    calls_before_dirty = len(_read_calls(gh_dir))
    sync.tick(force=True)
    dirty_writes = [
        c for c in _read_calls(gh_dir)[calls_before_dirty:]
        if c["method"] in ("POST", "PATCH") and "comments" in c["path"]
    ]
    eq("lobby_sync changed status throttled inside 5 min", len(dirty_writes), 0)

    # Backdate status_at > 5 minutes -> PATCHes existing status comment (no duplicate comment)
    state_path = alice_data / "lobby" / "state.json"
    st_doc = _read_json(state_path, {})
    st_doc[cid]["status_at"] = time.time() - 360.0
    state_path.write_text(json.dumps(st_doc), encoding="utf-8")
    calls_before_patch = len(_read_calls(gh_dir))
    sync.tick(force=True)
    patch_calls = [
        c for c in _read_calls(gh_dir)[calls_before_patch:]
        if c["method"] == "PATCH" and "comments/" in c["path"]
    ]
    eq("lobby_sync changed status patches after 5 min", len(patch_calls), 1)
    eq("lobby_sync still 1 comment after patch", len(_read_json(comments_path, [])), 1)
    eq("lobby_sync patched dirty value reflected", sync.view(cid)["members"][0]["dirty"], 3)

    # 5. PATCH returning 404 triggers fallback POST (R35)
    st_doc = _read_json(state_path, {})
    st_doc[cid]["status_id"] = 99999
    st_doc[cid]["status_at"] = time.time() - 1900.0
    state_path.write_text(json.dumps(st_doc), encoding="utf-8")
    calls_before_404 = len(_read_calls(gh_dir))
    sync.tick(force=True)
    after_404 = _read_calls(gh_dir)[calls_before_404:]
    eq("lobby_sync 404 patch observed", any(c["method"] == "PATCH" and c["status"] == 404 for c in after_404), True)
    eq("lobby_sync 404 patch followed by POST", any(c["method"] == "POST" and "/comments" in c["path"] and c["status"] == 201 for c in after_404), True)

    # Restore clean comments to just Alice's latest status comment before Bob joins
    cur_comments = _read_json(comments_path, [])
    alice_latest = [c for c in cur_comments if (c.get("user") or {}).get("login") == "alice"][-1:]
    comments_path.write_text(json.dumps(alice_latest, indent=2), encoding="utf-8")

    # 6. Second join by Bob reuses issue #1 and creates Bob's status comment
    os.environ["FAKE_GH_LOGIN"] = "bob"
    _setup_data_dir(bob_data, repo.resolve(), core_demo)
    j_bob = sync.join(cid)
    eq("lobby_sync bob join ok", j_bob.get("ok"), True)
    eq("lobby_sync bob join reuses issue", len(_read_json(issues_path, [])), 1)
    eq("lobby_sync bob join adds own status comment", len(_read_json(comments_path, [])), 2)
    v_bob = sync.view(cid)
    eq("lobby_sync bob members sorted by login", [m["login"] for m in v_bob["members"]], ["alice", "bob"])
    eq("lobby_sync bob initial unread", v_bob["unread"], 0)

    # Bob rejoining after losing local state reuses (PATCHes) his existing status comment (R35)
    (bob_data / "lobby" / "state.json").unlink()
    j_bob2 = sync.join(cid)
    eq("lobby_sync bob rejoin ok", j_bob2.get("ok"), True)
    eq("lobby_sync bob rejoin does not duplicate status", len(_read_json(comments_path, [])), 2)

    # 7. Posting validation & unread counts only others' newer messages
    os.environ["CODESTATS_DATA"] = str(alice_data)
    os.environ["FAKE_GH_LOGIN"] = "alice"
    eq("lobby_sync post empty rejected", sync.post(cid, "   ").get("ok"), False)
    eq("lobby_sync post >4000 rejected", sync.post(cid, "a" * 4001).get("ok"), False)
    p1 = sync.post(cid, "  Hello Bob  ")
    eq("lobby_sync alice post ok", p1.get("ok"), True)
    v_alice_after = sync.view(cid)
    eq("lobby_sync own message not unread", v_alice_after["unread"], 0)
    eq("lobby_sync own message mine True", v_alice_after["messages"][-1]["mine"], True)
    eq("lobby_sync posted text trimmed", v_alice_after["messages"][-1]["text"], "Hello Bob")

    os.environ["CODESTATS_DATA"] = str(bob_data)
    os.environ["FAKE_GH_LOGIN"] = "bob"
    sync.tick(force=True)
    v_bob_msg = sync.view(cid)
    eq("lobby_sync bob sees alice message unread=1", v_bob_msg["unread"], 1)
    eq("lobby_sync bob message mine False", v_bob_msg["messages"][-1]["mine"], False)

    # Bob posts his own reply -> unread stays 1 (own messages never count as unread)
    p2 = sync.post(cid, "Hi Alice")
    eq("lobby_sync bob post ok", p2.get("ok"), True)
    v_bob_msg2 = sync.view(cid)
    eq("lobby_sync bob own reply keeps unread=1", v_bob_msg2["unread"], 1)
    eq("lobby_sync messages oldest first", [m["text"] for m in v_bob_msg2["messages"]], ["Hello Bob", "Hi Alice"])

    # Bob marks read -> unread becomes 0; Alice posts another message -> unread becomes 1
    sync.mark_read(cid)
    eq("lobby_sync mark_read clears unread", sync.view(cid)["unread"], 0)

    os.environ["CODESTATS_DATA"] = str(alice_data)
    os.environ["FAKE_GH_LOGIN"] = "alice"
    sync.post(cid, "Follow up")

    os.environ["CODESTATS_DATA"] = str(bob_data)
    os.environ["FAKE_GH_LOGIN"] = "bob"
    sync.tick(force=True)
    eq("lobby_sync follow up counts unread=1", sync.view(cid)["unread"], 1)

    # 8. Open PRs fetched with separate pulls_etag and view_all() returns joined lobbies
    pulls_path = gh_dir / "repos" / "acme" / "demo" / "pulls.json"
    pulls_path.write_text(
        json.dumps([
            {
                "number": 7,
                "title": "Add lobby tests",
                "state": "open",
                "draft": True,
                "user": {"login": "alice"},
                "updated_at": "2026-12-08T00:00:00Z",
                "head": {"ref": "feat/lobby"},
                "html_url": "https://github.com/acme/demo/pull/7",
            }
        ]),
        encoding="utf-8",
    )
    sync.tick(force=True)
    prs = sync.view(cid)["prs"]
    eq("lobby_sync pr count", len(prs), 1)
    eq("lobby_sync pr fields", (prs[0]["number"], prs[0]["title"], prs[0]["login"], prs[0]["draft"], prs[0]["branch"]),
       (7, "Add lobby tests", "alice", True, "feat/lobby"))

    calls_before_pr304 = len(_read_calls(gh_dir))
    sync.tick(force=True)
    pr_gets = [c for c in _read_calls(gh_dir)[calls_before_pr304:] if c["method"] == "GET" and "/pulls" in c["path"]]
    eq("lobby_sync pulls 304", [c["status"] for c in pr_gets], [304])
    eq("lobby_sync pulls 304 preserves pr", len(sync.view(cid)["prs"]), 1)

    all_views = sync.view_all()
    eq("lobby_sync view_all count", len(all_views["lobbies"]), 1)
    eq("lobby_sync view_all cid", all_views["lobbies"][0]["cid"], cid)

    # 8b. GitHub failure keeps last good cached data and records error
    disabled_flag = gh_dir / "repos" / "acme" / "demo" / "issues_disabled"
    disabled_flag.write_text("1", encoding="utf-8")
    sync.tick(force=True)
    v_err = sync.view(cid)
    eq("lobby_sync error recorded on failure", bool(v_err["error"]), True)
    eq("lobby_sync error preserves members", [m["login"] for m in v_err["members"]], ["alice", "bob"])
    eq("lobby_sync error preserves messages", len(v_err["messages"]), 3)
    disabled_flag.unlink()

    # 9. Leave stops all calls (and remove_status=True deletes own status comment)
    os.environ["CODESTATS_DATA"] = str(alice_data)
    os.environ["FAKE_GH_LOGIN"] = "alice"
    l_alice = sync.leave(cid, remove_status=True)
    eq("lobby_sync alice leave ok", l_alice, {"ok": True})
    eq("lobby_sync alice view after leave", sync.view(cid)["joined"], False)
    calls_after_alice_leave = len(_read_calls(gh_dir))
    sync.tick(force=True)
    eq("lobby_sync alice leave stops all calls", len(_read_calls(gh_dir)), calls_after_alice_leave)

    os.environ["CODESTATS_DATA"] = str(bob_data)
    os.environ["FAKE_GH_LOGIN"] = "bob"
    l_bob = sync.leave(cid, remove_status=False)
    eq("lobby_sync bob leave ok", l_bob, {"ok": True})
    eq("lobby_sync bob view_all empty after leave", sync.view_all(), {"lobbies": []})
    calls_after_bob_leave = len(_read_calls(gh_dir))
    sync.tick(force=True)
    eq("lobby_sync bob leave stops all calls", len(_read_calls(gh_dir)), calls_after_bob_leave)
