"""Known-numbers checks for codestats.lobby.model and codestats.lobby.gh (LOBBY 2-5, 7, R33, R34)."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from codestats.lobby import gh, model
from codestats.scanner import scan
from make_fixture import build


def run(eq, tmp: Path) -> None:
    fx_root = tmp / "fixtures"
    build(fx_root)

    # ---- 1. build_status on fx-ahead (LOBBY 7)
    core_ahead = scan((fx_root / "fx-ahead").resolve())
    st = model.build_status(core_ahead, "alice", True)
    eq("lobby status v", st.get("v"), 1)
    eq("lobby status login", st.get("login"), "alice")
    eq("lobby status at numeric", isinstance(st.get("at"), (int, float)) and not isinstance(st.get("at"), bool), True)
    eq("lobby status branch", st.get("branch"), "main")
    eq("lobby status ahead", st.get("ahead"), 1)
    eq("lobby status dirty", st.get("dirty"), 0)
    eq("lobby status unpushed", st.get("unpushed"), ["c6 local"])
    eq("lobby status branches", st.get("branches"), [["feature", 2]])
    eq("lobby status worktrees", st.get("worktrees"), ["wt-branch"])
    eq("lobby status active", st.get("active"), True)

    # ---- 2. encode_status + parse_comment round-trip
    body = model.encode_status(st)
    eq("lobby encode starts with marker", body.startswith(model.STATUS_MARKER), True)
    eq(
        "lobby encode header line",
        "Loose ends of @alice's working copy, kept up to date by Codestats." in body,
        True,
    )
    eq("lobby encode has fenced json", "```json" in body, True)

    ok_comment = {
        "id": 10,
        "body": body,
        "user": {"login": "alice"},
        "author_association": "OWNER",
        "created_at": "2026-12-07T12:00:00Z",
        "updated_at": "2026-12-07T12:05:00Z",
    }
    parsed = model.parse_comment(ok_comment)
    eq("lobby round-trip kind", parsed[0] if parsed else None, "status")
    eq("lobby round-trip status", parsed[1] if parsed else None, st)

    # CRLF body round-trip
    crlf_comment = dict(ok_comment, body=body.replace("\n", "\r\n"))
    parsed_crlf = model.parse_comment(crlf_comment)
    eq("lobby round-trip crlf", parsed_crlf, ("status", st))

    # ---- 3. allowed() and outsider rejection
    eq("lobby allowed OWNER", model.allowed({"author_association": "OWNER"}), True)
    eq("lobby allowed MEMBER", model.allowed({"author_association": "MEMBER"}), True)
    eq("lobby allowed COLLABORATOR", model.allowed({"author_association": "COLLABORATOR"}), True)
    eq("lobby allowed NONE", model.allowed({"author_association": "NONE"}), False)
    eq("lobby allowed CONTRIBUTOR", model.allowed({"author_association": "CONTRIBUTOR"}), False)

    outsider_status = dict(ok_comment, author_association="NONE")
    eq("lobby reject outsider status", model.parse_comment(outsider_status), None)
    outsider_msg = {
        "id": 11,
        "body": "hello from outsider",
        "user": {"login": "mallory"},
        "author_association": "NONE",
        "created_at": "2026-12-07T12:00:00Z",
    }
    eq("lobby reject outsider message", model.parse_comment(outsider_msg), None)

    # ---- 4. Mismatched login, wrong version, bad JSON, wrong types -> rejected (None, not message)
    spoof_comment = dict(ok_comment, user={"login": "bob"})
    eq("lobby reject login mismatch", model.parse_comment(spoof_comment), None)

    bad_json_comment = dict(
        ok_comment,
        body=f"{model.STATUS_MARKER}\nLoose ends of @alice's working copy, kept up to date by Codestats.\n\n```json\n{{broken\n```\n",
    )
    eq("lobby reject bad json status", model.parse_comment(bad_json_comment), None)

    def _status_comment(payload: dict) -> dict:
        return {
            "id": 20,
            "body": f"{model.STATUS_MARKER}\nLoose ends of @alice's working copy, kept up to date by Codestats.\n\n```json\n{json.dumps(payload)}\n```\n",
            "user": {"login": "alice"},
            "author_association": "MEMBER",
            "created_at": "2026-12-07T12:00:00Z",
        }

    eq("lobby reject v=2", model.parse_comment(_status_comment(dict(st, v=2))), None)
    eq("lobby reject dirty str", model.parse_comment(_status_comment(dict(st, dirty="1"))), None)
    eq("lobby reject dirty bool", model.parse_comment(_status_comment(dict(st, dirty=True))), None)
    eq("lobby reject dirty negative", model.parse_comment(_status_comment(dict(st, dirty=-1))), None)
    eq("lobby reject ahead negative", model.parse_comment(_status_comment(dict(st, ahead=-2))), None)
    eq("lobby reject active int", model.parse_comment(_status_comment(dict(st, active=1))), None)
    eq("lobby reject unpushed non-list", model.parse_comment(_status_comment(dict(st, unpushed="x"))), None)
    eq("lobby reject branches bad elem", model.parse_comment(_status_comment(dict(st, branches=[["f", "2"]]))), None)

    # ---- 5. Caps, unknown keys dropped, non-positive branch counts filtered
    oversized = {
        "v": 1,
        "login": "alice",
        "at": 1700000000,
        "branch": "b" * 250,
        "ahead": 3,
        "dirty": 2,
        "unpushed": ["s" * 150 for _ in range(15)],
        "branches": [["zero", 0], ["neg", -3]] + [[f"br-{i}-" + "x" * 220, i + 1] for i in range(12)],
        "worktrees": [f"wt-{i}-" + "y" * 220 for i in range(12)],
        "active": False,
        "evil_extra": "should be dropped",
    }
    p_over = model.parse_comment(_status_comment(oversized))
    eq("lobby over-sized parsed", p_over is not None and p_over[0] == "status", True)
    os_data = p_over[1] if p_over else {}
    eq("lobby unknown key dropped", "evil_extra" in os_data, False)
    eq("lobby branch capped 200", len(os_data.get("branch", "")), 200)
    eq("lobby unpushed list capped 10", len(os_data.get("unpushed", [])), 10)
    eq("lobby unpushed str capped 100", len(os_data.get("unpushed", [""])[0]), 100)
    eq("lobby branches filtered & capped 10", len(os_data.get("branches", [])), 10)
    eq("lobby branches first is positive", os_data.get("branches", [["", 0]])[0][1], 1)
    eq("lobby branches name capped 200", len(os_data.get("branches", [["", 0]])[0][0]), 200)
    eq("lobby worktrees capped 10", len(os_data.get("worktrees", [])), 10)
    eq("lobby worktrees name capped 200", len(os_data.get("worktrees", [""])[0]), 200)

    # ---- 6. Message parsing, timestamp, and 4,000-char cap
    msg_comment = {
        "id": 42,
        "body": "m" * 4500,
        "user": {"login": "alice"},
        "author_association": "COLLABORATOR",
        "created_at": "2026-12-07T12:00:00Z",
    }
    p_msg = model.parse_comment(msg_comment)
    want_ts = datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc).timestamp()
    eq("lobby message kind", p_msg[0] if p_msg else None, "message")
    eq("lobby message id", p_msg[1]["id"] if p_msg else None, 42)
    eq("lobby message login", p_msg[1]["login"] if p_msg else None, "alice")
    eq("lobby message ts", p_msg[1]["ts"] if p_msg else None, want_ts)
    eq("lobby message text capped 4000", len(p_msg[1]["text"]) if p_msg else None, 4000)

    # ---- 7. Secret redaction in build_status (checked BEFORE 100-char cut) & detached worktree
    planted_aws = "AKIA" + "0123456789ABCDEF"
    planted_tail = ("prefix " * 14) + "sk-" + ("a1b2c3d4e5" * 3)
    secret_core = {
        "root": "G:\\secret-local-path",
        "git": {
            "branch": "main",
            "ahead": 2,
            "dirty": 1,
            "changes": [["M", "private_uncommitted.txt"]],
            "unpushed": [
                ["abc1234", f"add key {planted_aws} for test", 1700000001],
                ["def5678", planted_tail, 1700000002],
                ["9999999", "normal commit subject", 1700000003],
            ],
            "branches": [["main", 1700000000, 0, 0, True, 0]],
            "worktrees": [["G:/secret-local-path-wt", "", "abc1234", 1700000000]],
        },
    }
    st_sec = model.build_status(secret_core, "alice", False)
    enc_sec = model.encode_status(st_sec)
    eq("lobby secret redacted", st_sec["unpushed"], ["[removed]", "[removed]", "normal commit subject"])
    eq("lobby secret absent from encoded", (planted_aws not in enc_sec) and ("sk-a1b2c3" not in enc_sec), True)
    eq("lobby private paths absent", ("secret-local-path" not in enc_sec) and ("private_uncommitted" not in enc_sec), True)
    eq("lobby detached worktree label", st_sec["worktrees"], ["detached"])

    # ---- 8. pick_lobby_issue (LOBBY 5, R33)
    issues = [
        {"number": 2, "title": "Other", "body": model.LOBBY_BODY, "state": "open"},
        {"number": 3, "title": model.LOBBY_TITLE, "body": "no marker", "state": "open"},
        {"number": 4, "title": model.LOBBY_TITLE, "body": model.LOBBY_BODY, "state": "closed"},
        {"number": 5, "title": model.LOBBY_TITLE, "body": model.LOBBY_BODY, "state": "open", "pull_request": {}},
        {"number": 9, "title": model.LOBBY_TITLE, "body": model.LOBBY_BODY, "state": "open"},
        {"number": 6, "title": model.LOBBY_TITLE, "body": model.LOBBY_MARKER + "\nhello", "state": "open"},
    ]
    eq("lobby pick lowest valid issue", model.pick_lobby_issue(issues), 6)
    eq("lobby pick none when empty", model.pick_lobby_issue([]), None)

    # ---- 9. gh.repo_of (LOBBY 3, R34)
    eq("gh repo_of https .git", gh.repo_of({"git": {"origin": "https://github.com/octo/demo.git"}}), ("octo", "demo"))
    eq("gh repo_of https slash", gh.repo_of({"git": {"origin": "https://github.com/octo/demo/"}}), ("octo", "demo"))
    eq("gh repo_of scp ssh", gh.repo_of({"git": {"origin": "git@github.com:octo/demo.git"}}), ("octo", "demo"))
    eq("gh repo_of ssh url", gh.repo_of({"git": {"origin": "ssh://git@github.com/octo/demo.git"}}), ("octo", "demo"))
    eq("gh repo_of non-github", gh.repo_of({"git": {"origin": "https://gitlab.com/octo/demo.git"}}), None)
    eq("gh repo_of traversal rejected", gh.repo_of({"git": {"origin": "https://github.com/../etc"}}), None)
    eq("gh repo_of extra path rejected", gh.repo_of({"git": {"origin": "https://github.com/octo/demo/extra"}}), None)
    eq("gh repo_of non-git", gh.repo_of({"is_git": False}), None)
    eq("gh repo_of None", gh.repo_of(None), None)

    # ---- 10. gh.py against fake_gh.py (R33, R34)
    fake_dir = tmp / "gh_state"
    saved_dir = os.environ.get("FAKE_GH_DIR")
    saved_login = os.environ.get("FAKE_GH_LOGIN")
    try:
        os.environ["FAKE_GH_DIR"] = str(fake_dir)
        os.environ["FAKE_GH_LOGIN"] = "alice"
        eq("gh me alice", gh.me(), "alice")
        os.environ["FAKE_GH_LOGIN"] = "bob"
        eq("gh me switches to bob", gh.me(), "bob")
        os.environ["FAKE_GH_LOGIN"] = ""
        eq("gh me unauth None", gh.me(), None)
        os.environ["FAKE_GH_LOGIN"] = "alice"
        eq("gh me after unauth works", gh.me(), "alice")

        # find_lobby / find_or_create_lobby
        eq("gh find_lobby empty", gh.find_lobby("octo", "demo"), (None, None))
        num1, err1 = gh.find_or_create_lobby("octo", "demo")
        eq("gh create lobby num", num1, 1)
        eq("gh create lobby err", err1, None)
        num2, err2 = gh.find_or_create_lobby("octo", "demo")
        eq("gh reuse lobby num", num2, 1)
        eq("gh reuse lobby err", err2, None)

        # Issues disabled -> 410 -> exact message
        disabled_dir = fake_dir / "repos" / "octo" / "noissues"
        disabled_dir.mkdir(parents=True, exist_ok=True)
        (disabled_dir / "issues_disabled").write_text("", encoding="utf-8")
        eq(
            "gh disabled issues error",
            gh.find_or_create_lobby("octo", "noissues"),
            (None, "Issues are turned off for this repository."),
        )

        # Comments, ETag/304, DELETE 204, pagination (>100 comments)
        st_post, c_post, _ = gh.api("POST", "/repos/octo/demo/issues/1/comments", body={"body": "hi"})
        eq("gh post comment 201", st_post, 201)
        c_id = c_post.get("id", 0) if isinstance(c_post, dict) else 0

        st_l1, comments1, etag1 = gh.list_comments("octo", "demo", 1)
        eq("gh list comments 200", st_l1, 200)
        eq("gh list comments len", len(comments1) if comments1 is not None else -1, 1)
        eq("gh list comments etag set", bool(etag1), True)

        st_304, comments_304, etag_304 = gh.list_comments("octo", "demo", 1, etag=etag1)
        eq("gh list comments 304", st_304, 304)
        eq("gh list comments 304 data None", comments_304, None)
        eq("gh list comments 304 etag kept", etag_304, etag1)

        st_del, del_data, _ = gh.api("DELETE", f"/repos/octo/demo/issues/comments/{c_id}")
        eq("gh delete 204", st_del, 204)
        eq("gh delete data None", del_data, None)

        # Pagination: plant 105 comments on issue 1
        planted = [
            {
                "id": i + 1,
                "issue_number": 1,
                "body": f"msg {i + 1}",
                "user": {"login": "alice"},
                "author_association": "MEMBER",
                "created_at": "2026-12-07T12:00:00Z",
                "updated_at": "2026-12-07T12:00:00Z",
            }
            for i in range(105)
        ]
        (fake_dir / "repos" / "octo" / "demo" / "comments.json").write_text(
            json.dumps(planted), encoding="utf-8"
        )
        st_pg, pg_comments, _ = gh.list_comments("octo", "demo", 1)
        eq("gh paginated 200", st_pg, 200)
        eq("gh paginated count 105", len(pg_comments) if pg_comments is not None else -1, 105)
    finally:
        if saved_dir is None:
            os.environ.pop("FAKE_GH_DIR", None)
        else:
            os.environ["FAKE_GH_DIR"] = saved_dir
        if saved_login is None:
            os.environ.pop("FAKE_GH_LOGIN", None)
        else:
            os.environ["FAKE_GH_LOGIN"] = saved_login
