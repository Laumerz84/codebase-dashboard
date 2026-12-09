"""Lobby safety end-to-end check (PLAN 7.4, LOBBY 1-8, R2, R16, R35, R55, R57).

    python e2e\\check_lobby.py                  runs against ports 8791 and 8792
    python e2e\\check_lobby.py --port-a 8846 --port-b 8847

Verifies with two isolated dashboard servers (alice and bob) and one shared fake_gh dir:
1. Not joined: zero gh calls even after viewing Lobby / Lobbies / Settings pages and APIs.
2. Alice joins: one lobby issue is created and one status comment is published.
3. Status privacy: Alice's published status comment contains no uncommitted file names,
   no Claude session titles, and none of the fixture's planted secret (unpushed secret
   subjects are redacted to "[removed]").
4. Bob joins: the same lobby issue is reused (no duplicate issue).
5. Alice posts: Bob's lobby shows the message within one refresh and counts it unread.
6. Untrusted comments planted in fake_gh: a comment containing <script> renders escaped
   as plain text on /c/<cid>/lobby and /lobbies; an outsider comment (author_association
   NONE) is neither returned by the API nor shown in HTML.
7. Leaving stops all calls: Alice leaves with remove=1 (status deleted, Alice's calls
   stop), then Bob leaves with remove=0 (zero calls from either dashboard).

Never touches port 8765, live data files, real GitHub, or real Claude projects, and
never prints the planted secret value (PLAN rules 3, 7, 11).
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

E2E_DIR = Path(__file__).resolve().parent
REPO = E2E_DIR.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(E2E_DIR) not in sys.path:
    sys.path.insert(0, str(E2E_DIR))

import common  # noqa: E402
import fake_gh  # noqa: E402
import make_fixture  # noqa: E402

OWNER = "testorg"
REPO_NAME = "fx-lobby"
ORIGIN_URL = f"https://github.com/{OWNER}/{REPO_NAME}.git"

# Constructed without embedding a raw literal in check output (PLAN rule 11).
_SECRET_PREFIX = "AKIA"
_SECRET_BODY = "9X8Y7Z6W5V4U3T2S"
PLANTED_SECRET = _SECRET_PREFIX + _SECRET_BODY

UNCOMMITTED_FILE = "private_uncommitted_draft.txt"
SESSION_TITLE = "Private Claude Session Alpha 7492"
CLEAN_UNPUSHED_SUBJECT = "c3 clean unpushed change"
ALICE_MESSAGE = "Hello Bob from Alice"
XSS_RAW = "<script>window.__xss_ran=1</script> safe marker 4821"
XSS_ESCAPED = html.escape(XSS_RAW)
OUTSIDER_LOGIN = "outsider_9917"
OUTSIDER_TEXT = "OUTSIDER_INTRUSION_MARKER_9917"

POLL_SECONDS = 0.5


def _iso_utc(offset_seconds: float = 0.0) -> str:
    dt = datetime.now(timezone.utc) + timedelta(seconds=offset_seconds)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _build_lobby_fixture(tmp: Path) -> tuple[Path, Path]:
    """Create a temp git repo with a github.com origin, secret, dirty file, and fake Claude session."""
    repo = make_fixture.new_repo(tmp / REPO_NAME)
    now = datetime.now().replace(microsecond=0)

    make_fixture.write(repo / "README.md", "# Lobby Fixture\n\nTemporary repo for check_lobby.\n")
    make_fixture.write(repo / "src" / "app.py", make_fixture.py(12, ["plain"], 1))
    make_fixture.write(repo / "src" / "creds.py", f'AWS_KEY = "{PLANTED_SECRET}"\n')
    make_fixture.commit(repo, "c1 initial commit", when=now - timedelta(days=2))

    # Configure github.com origin and local tracking ref without any network call.
    make_fixture.run_git(repo, "remote", "add", "origin", ORIGIN_URL)
    head_proc = _git_output(repo, "rev-parse", "HEAD")
    make_fixture.run_git(repo, "update-ref", "refs/remotes/origin/main", head_proc)
    make_fixture.run_git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    make_fixture.run_git(repo, "branch", "--set-upstream-to=origin/main", "main")

    # Unpushed commit whose subject matches a CONTRACTS 6.6 secret pattern (must become "[removed]").
    make_fixture.write(repo / "src" / "app.py", make_fixture.py(14, ["plain"], 1))
    make_fixture.commit(repo, f"c2 wip {PLANTED_SECRET} local", when=now - timedelta(hours=4))

    # Clean unpushed commit so we verify normal unpushed subjects still publish.
    make_fixture.write(repo / "src" / "app.py", make_fixture.py(16, ["plain"], 1))
    make_fixture.commit(repo, CLEAN_UNPUSHED_SUBJECT, when=now - timedelta(hours=2))

    # Uncommitted file whose name must never appear in the published lobby status.
    make_fixture.write(repo / UNCOMMITTED_FILE, "private uncommitted notes\n")

    # Fake Claude Code session file matching codestats/analyzers/sessions.py.
    claude_dir = tmp / "claude_projects"
    encoded = re.sub(r"[^A-Za-z0-9]", "-", str(repo.resolve()))
    sess_file = claude_dir / encoded / "sess-lobby-001.jsonl"
    sess_lines = [
        json.dumps({"type": "user", "timestamp": _iso_utc(-30), "message": "working"}),
        json.dumps({"type": "custom-title", "customTitle": SESSION_TITLE}),
    ]
    make_fixture.write(sess_file, "\n".join(sess_lines) + "\n")

    return repo.resolve(), claude_dir


def _git_output(root: Path, *args: str) -> str:
    import subprocess

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    r = subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        creationflags=flags,
    )
    return r.stdout.strip()


def _read_calls(gh_dir: Path) -> list[dict]:
    path = gh_dir / "calls.jsonl"
    if not path.exists():
        return []
    out: list[dict] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _read_repo_json(gh_dir: Path, filename: str) -> list[dict]:
    path = gh_dir / "repos" / OWNER / REPO_NAME / filename
    with fake_gh._dir_lock(gh_dir):
        data = fake_gh._load_json(path, [])
    return data if isinstance(data, list) else []


def _plant_comments(gh_dir: Path, issue_num: int, entries: list[tuple[str, str, str]]) -> list[int]:
    """Plant comments directly into fake_gh's JSON files (R55). Returns assigned comment ids."""
    path = gh_dir / "repos" / OWNER / REPO_NAME / "comments.json"
    ids: list[int] = []
    with fake_gh._dir_lock(gh_dir):
        comments = fake_gh._load_json(path, [])
        if not isinstance(comments, list):
            comments = []
        next_id = max((int(c.get("id", 0)) for c in comments if isinstance(c, dict)), default=0) + 1
        for offset, (login, assoc, body) in enumerate(entries, start=1):
            ts = _iso_utc(offset)
            comments.append(
                {
                    "id": next_id,
                    "issue_number": issue_num,
                    "body": body,
                    "user": {"login": login},
                    "author_association": assoc,
                    "html_url": f"https://github.com/{OWNER}/{REPO_NAME}/issues/{issue_num}#issuecomment-{next_id}",
                    "created_at": ts,
                    "updated_at": ts,
                }
            )
            ids.append(next_id)
            next_id += 1
        fake_gh._save_json(path, comments)
    return ids


def _get_json(port: int, path: str) -> tuple[int, dict]:
    st, _, text = common.get(port, path)
    try:
        data = json.loads(text)
    except ValueError:
        data = {}
    return st, data if isinstance(data, dict) else {}


def _post_json(port: int, path: str, fields: dict) -> tuple[int, dict]:
    st, text = common.post(port, path, fields)
    try:
        data = json.loads(text)
    except ValueError:
        data = {}
    return st, data if isinstance(data, dict) else {}


def _wait_lobby(port: int, cid: str, pred, timeout: float = 6.0) -> dict:
    """Poll GET /api/lobby?id=<cid> until pred(view) is truthy or timeout expires."""
    deadline = time.monotonic() + timeout
    last_view: dict = {}
    while time.monotonic() < deadline:
        st, view = _get_json(port, f"/api/lobby?id={cid}")
        if st == 200:
            last_view = view
            if pred(view):
                return view
        time.sleep(0.15)
    return last_view


def _parse_ports(argv: list[str] | None = None) -> tuple[int, int]:
    default_a = int(os.environ.get("CODESTATS_LOBBY_PORT_A", "8791"))
    default_b = int(os.environ.get("CODESTATS_LOBBY_PORT_B", "8792"))
    parser = argparse.ArgumentParser(description="Codebase Dashboard lobby safety check (PLAN 7.4)")
    parser.add_argument("--port-a", type=int, default=default_a, help="Alice dashboard port (default 8791)")
    parser.add_argument("--port-b", type=int, default=default_b, help="Bob dashboard port (default 8792)")
    ns = parser.parse_args(argv)
    if ns.port_a < 8791 or ns.port_b < 8791 or ns.port_a == ns.port_b:
        raise ValueError(f"ports must be distinct and >= 8791, got {ns.port_a} and {ns.port_b}")
    return ns.port_a, ns.port_b


def main(argv: list[str] | None = None) -> int:
    port_a, port_b = _parse_ports(argv)
    tmp = Path(tempfile.mkdtemp(prefix="codestats-lobby-"))
    try:
        repo, claude_dir = _build_lobby_fixture(tmp)
        gh_dir = tmp / "fake_gh"
        agy_dir = tmp / "fake_agy"
        alice_data = tmp / "alice_data"
        bob_data = tmp / "bob_data"
        gh_dir.mkdir(parents=True, exist_ok=True)
        (gh_dir / "associations.json").write_text(
            json.dumps({"alice": "OWNER", "bob": "MEMBER", OUTSIDER_LOGIN: "NONE"}, indent=2),
            encoding="utf-8",
        )

        alice_env = common.fake_env(gh_dir, "alice", agy_dir)
        alice_env["CODESTATS_CLAUDE_PROJECTS"] = str(claude_dir)
        alice_env["CODESTATS_LOBBY_POLL"] = str(POLL_SECONDS)

        bob_env = common.fake_env(gh_dir, "bob", agy_dir)
        bob_env["CODESTATS_CLAUDE_PROJECTS"] = str(claude_dir)
        bob_env["CODESTATS_LOBBY_POLL"] = str(POLL_SECONDS)

        with common.Server(port_a, alice_data, env=alice_env), common.Server(port_b, bob_data, env=bob_env):
            # 1. Register and scan the fixture on both dashboards.
            cid_a = common.register(port_a, repo)
            cid_b = common.register(port_b, repo)
            common.wait_idle(port_a, timeout=120, raise_on_error=True)
            common.wait_idle(port_b, timeout=120, raise_on_error=True)
            common.check("fixture scanned on both dashboards", cid_a == cid_b and bool(cid_a), f"cid={cid_a}")
            cid = cid_a

            # Verify fixture preconditions so privacy checks cannot pass vacuously.
            secrets_doc = json.loads((alice_data / "cache" / cid / "secrets.json").read_text(encoding="utf-8"))
            sessions_doc = json.loads((alice_data / "cache" / cid / "sessions.json").read_text(encoding="utf-8"))
            core_doc = json.loads((alice_data / "cache" / cid / "core.json").read_text(encoding="utf-8"))
            common.check(
                "fixture preconditions (secret, session, dirty file detected)",
                bool((secrets_doc.get("data") or {}).get("findings"))
                and any(s.get("title") == SESSION_TITLE for s in (sessions_doc.get("data") or {}).get("sessions", []))
                and (core_doc.get("git") or {}).get("dirty") == 1,
                f"findings={len((secrets_doc.get('data') or {}).get('findings', []))}, "
                f"dirty={(core_doc.get('git') or {}).get('dirty')}",
            )

            # 2. Not joined: zero gh calls even after viewing lobby / lobbies / settings.
            st_a_lobby, v_a0 = _get_json(port_a, f"/api/lobby?id={cid}")
            _get_json(port_a, "/api/lobbies")
            _get_json(port_b, f"/api/lobby?id={cid}")
            common.get(port_a, f"/c/{cid}/lobby")
            common.get(port_a, "/lobbies")
            common.get(port_a, "/settings")
            time.sleep(POLL_SECONDS * 2.2)

            common.check(
                "not joined: view reports can_join=True and joined=False",
                st_a_lobby == 200 and v_a0.get("can_join") is True and v_a0.get("joined") is False,
                f"status={st_a_lobby}, can_join={v_a0.get('can_join')}, joined={v_a0.get('joined')}",
            )
            calls_before = _read_calls(gh_dir)
            common.check("not joined: zero gh calls", len(calls_before) == 0, f"calls={len(calls_before)}")

            # 3. Alice joins: one issue created, one status comment published.
            st_join_a, res_join_a = _post_json(port_a, "/api/lobby/join", {"id": cid})
            common.check(
                "alice joins lobby",
                st_join_a == 200 and res_join_a.get("ok") is True,
                f"status={st_join_a}, resp={res_join_a}",
            )

            issues_after_a = _read_repo_json(gh_dir, "issues.json")
            comments_after_a = _read_repo_json(gh_dir, "comments.json")
            common.check(
                "alice join creates exactly one lobby issue",
                len(issues_after_a) == 1
                and issues_after_a[0].get("title") == "Codestats lobby"
                and str(issues_after_a[0].get("body") or "").startswith("<!-- codestats-lobby v1 -->"),
                f"issues={len(issues_after_a)}",
            )
            issue_num = int(issues_after_a[0]["number"]) if issues_after_a else 1

            alice_status_comments = [
                c
                for c in comments_after_a
                if (c.get("user") or {}).get("login") == "alice"
                and str(c.get("body") or "").startswith("<!-- codestats-status v1 -->")
            ]
            common.check(
                "alice join creates exactly one status comment",
                len(comments_after_a) == 1 and len(alice_status_comments) == 1,
                f"total_comments={len(comments_after_a)}, alice_status={len(alice_status_comments)}",
            )

            # 4. Status privacy: no uncommitted file names, no session titles, no planted secret.
            alice_status_body = str(alice_status_comments[0].get("body") or "") if alice_status_comments else ""
            alice_status_id = alice_status_comments[0].get("id") if alice_status_comments else None
            all_published_text = json.dumps(issues_after_a) + "\n" + alice_status_body

            common.check(
                "alice status hides uncommitted file names",
                bool(alice_status_body) and UNCOMMITTED_FILE not in all_published_text,
                "checked raw published payload",
            )
            common.check(
                "alice status hides Claude session titles",
                bool(alice_status_body) and SESSION_TITLE not in all_published_text,
                "checked raw published payload",
            )
            common.check(
                "alice status hides planted secret and redacts secret subject",
                bool(alice_status_body)
                and PLANTED_SECRET not in all_published_text
                and "[removed]" in alice_status_body
                and CLEAN_UNPUSHED_SUBJECT in alice_status_body,
                "redacted=[removed] present, planted secret absent",
            )

            # 5. Bob joins: reuses the exact same issue.
            st_join_b, res_join_b = _post_json(port_b, "/api/lobby/join", {"id": cid})
            common.check(
                "bob joins lobby",
                st_join_b == 200 and res_join_b.get("ok") is True,
                f"status={st_join_b}, resp={res_join_b}",
            )
            issues_after_b = _read_repo_json(gh_dir, "issues.json")
            comments_after_b = _read_repo_json(gh_dir, "comments.json")
            common.check(
                "bob join reuses the same lobby issue",
                len(issues_after_b) == 1 and int(issues_after_b[0].get("number", -1)) == issue_num,
                f"issues={len(issues_after_b)}, issue_num={issue_num}",
            )
            status_logins = sorted(
                str((c.get("user") or {}).get("login") or "")
                for c in comments_after_b
                if str(c.get("body") or "").startswith("<!-- codestats-status v1 -->")
            )
            common.check(
                "both alice and bob have status comments",
                status_logins == ["alice", "bob"],
                f"logins={status_logins}",
            )

            # 6. Alice posts; Bob's lobby shows it within one refresh and counts it unread.
            st_post, res_post = _post_json(port_a, "/api/lobby/post", {"id": cid, "text": ALICE_MESSAGE})
            common.check(
                "alice posts message",
                st_post == 200 and res_post.get("ok") is True,
                f"status={st_post}, resp={res_post}",
            )

            # Trigger watching on Bob and wait for one background refresh cycle.
            bob_view = _wait_lobby(
                port_b,
                cid,
                lambda v: any(m.get("text") == ALICE_MESSAGE for m in v.get("messages", [])),
                timeout=max(5.0, POLL_SECONDS * 8),
            )
            bob_msgs = bob_view.get("messages", [])
            common.check(
                "bob receives alice's message within one refresh",
                any(m.get("login") == "alice" and m.get("text") == ALICE_MESSAGE and m.get("mine") is False for m in bob_msgs),
                f"messages={len(bob_msgs)}",
            )
            common.check(
                "bob counts alice's message unread",
                bob_view.get("unread") == 1,
                f"unread={bob_view.get('unread')}",
            )

            # 7. Plant <script> comment and outsider (author_association=NONE) comment in fake_gh.
            _plant_comments(
                gh_dir,
                issue_num,
                [
                    ("alice", "OWNER", XSS_RAW),
                    (OUTSIDER_LOGIN, "NONE", OUTSIDER_TEXT),
                ],
            )
            bob_view2 = _wait_lobby(
                port_b,
                cid,
                lambda v: any(XSS_RAW in str(m.get("text") or "") for m in v.get("messages", [])),
                timeout=max(5.0, POLL_SECONDS * 8),
            )
            bob_msgs2 = bob_view2.get("messages", [])
            common.check(
                "api includes planted <script> message and drops outsider (NONE)",
                any(m.get("text") == XSS_RAW for m in bob_msgs2)
                and not any(OUTSIDER_TEXT in str(m.get("text") or "") or m.get("login") == OUTSIDER_LOGIN for m in bob_msgs2)
                and not any(m.get("login") == OUTSIDER_LOGIN for m in bob_view2.get("members", [])),
                f"messages={len(bob_msgs2)}, unread={bob_view2.get('unread')}",
            )
            common.check(
                "outsider comment is not counted as unread",
                bob_view2.get("unread") == 2,
                f"unread={bob_view2.get('unread')}",
            )

            # Check server-rendered HTML on /c/<cid>/lobby and /lobbies (W46-9 / R57).
            st_tab, _, html_tab = common.get(port_b, f"/c/{cid}/lobby")
            common.check(
                "lobby tab renders <script> escaped as plain text",
                st_tab == 200
                and "Traceback (most recent call last)" not in html_tab
                and XSS_RAW not in html_tab
                and XSS_ESCAPED in html_tab,
                f"status={st_tab}, raw_present={XSS_RAW in html_tab}, escaped_present={XSS_ESCAPED in html_tab}",
            )
            common.check(
                "lobby tab does not show outsider comment",
                st_tab == 200 and OUTSIDER_TEXT not in html_tab and OUTSIDER_LOGIN not in html_tab,
                f"status={st_tab}",
            )

            st_all, _, html_all = common.get(port_b, "/lobbies")
            common.check(
                "lobbies page renders <script> escaped as plain text",
                st_all == 200
                and "Traceback (most recent call last)" not in html_all
                and XSS_RAW not in html_all
                and XSS_ESCAPED in html_all,
                f"status={st_all}, raw_present={XSS_RAW in html_all}, escaped_present={XSS_ESCAPED in html_all}",
            )
            common.check(
                "lobbies page does not show outsider comment",
                st_all == 200 and OUTSIDER_TEXT not in html_all and OUTSIDER_LOGIN not in html_all,
                f"status={st_all}",
            )

            # Mark read resets unread to 0 without making gh calls.
            st_read, res_read = _post_json(port_b, "/api/lobby/read", {"id": cid})
            _, bob_after_read = _get_json(port_b, f"/api/lobby?id={cid}")
            common.check(
                "mark_read clears unread count",
                st_read == 200 and res_read.get("ok") is True and bob_after_read.get("unread") == 0,
                f"unread={bob_after_read.get('unread')}",
            )

            # 8. Leaving stops all calls (W46-10 / R57: Alice remove=1, Bob remove=0).
            st_leave_a, res_leave_a = _post_json(port_a, "/api/lobby/leave", {"id": cid, "remove": "1"})
            common.check(
                "alice leaves lobby with remove=1",
                st_leave_a == 200 and res_leave_a.get("ok") is True,
                f"status={st_leave_a}, resp={res_leave_a}",
            )
            comments_after_leave_a = _read_repo_json(gh_dir, "comments.json")
            common.check(
                "alice status comment removed on leave(remove=1)",
                alice_status_id is not None
                and not any(c.get("id") == alice_status_id for c in comments_after_leave_a),
                f"remaining_comments={len(comments_after_leave_a)}",
            )

            alice_calls_at_leave = sum(1 for c in _read_calls(gh_dir) if c.get("login") == "alice")
            _, v_a_left = _get_json(port_a, f"/api/lobby?id={cid}")
            time.sleep(POLL_SECONDS * 3.0)
            alice_calls_later = sum(1 for c in _read_calls(gh_dir) if c.get("login") == "alice")
            common.check(
                "alice makes zero gh calls after leaving",
                v_a_left.get("joined") is False and alice_calls_later == alice_calls_at_leave,
                f"before={alice_calls_at_leave}, after={alice_calls_later}",
            )

            st_leave_b, res_leave_b = _post_json(port_b, "/api/lobby/leave", {"id": cid, "remove": "0"})
            common.check(
                "bob leaves lobby with remove=0",
                st_leave_b == 200 and res_leave_b.get("ok") is True,
                f"status={st_leave_b}, resp={res_leave_b}",
            )

            total_calls_at_leave = len(_read_calls(gh_dir))
            _, v_b_left = _get_json(port_b, f"/api/lobby?id={cid}")
            _get_json(port_a, "/api/lobbies")
            _get_json(port_b, "/api/lobbies")
            time.sleep(POLL_SECONDS * 3.0)
            total_calls_later = len(_read_calls(gh_dir))
            common.check(
                "zero gh calls from either dashboard after both leave",
                v_b_left.get("joined") is False and total_calls_later == total_calls_at_leave,
                f"before={total_calls_at_leave}, after={total_calls_later}",
            )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    return common.finish()


if __name__ == "__main__":
    raise SystemExit(main())
