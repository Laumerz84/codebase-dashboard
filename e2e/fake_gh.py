"""Fake `gh api` CLI for lobby tests (standard library only).

Implements the GitHub REST API calls listed in LOBBY.md section 3:
  GET    /user
  GET    /repos/{o}/{n}/issues?state=open&per_page=100
  POST   /repos/{o}/{n}/issues
  GET    /repos/{o}/{n}/issues/{num}/comments?per_page=100[&page=P]
  POST   /repos/{o}/{n}/issues/{num}/comments
  PATCH  /repos/{o}/{n}/issues/comments/{id}
  DELETE /repos/{o}/{n}/issues/comments/{id}
  GET    /repos/{o}/{n}/pulls?state=open&per_page=50

State layout under FAKE_GH_DIR:
  associations.json                  {login: association} (default "MEMBER")
  calls.jsonl                        {"ts","login","method","path","status"} per line
  repos/<owner>/<name>/issues.json   list of GitHub issue dicts
  repos/<owner>/<name>/comments.json list of GitHub comment dicts
  repos/<owner>/<name>/pulls.json    list of GitHub PR dicts (default [])
  repos/<owner>/<name>/issues_disabled  (if present, issues endpoints answer 410 Gone)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]

HTTP_REASONS = {
    200: "OK",
    201: "Created",
    204: "No Content",
    304: "Not Modified",
    400: "Bad Request",
    401: "Unauthorized",
    404: "Not Found",
    410: "Gone",
    422: "Unprocessable Entity",
    500: "Internal Server Error",
}


def _iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@contextmanager
def _dir_lock(base: Path):
    """Cross-process file lock on FAKE_GH_DIR so two test dashboards never race."""
    base.mkdir(parents=True, exist_ok=True)
    lock_path = base / ".lock"
    f = lock_path.open("a+b")
    locked = False
    try:
        if msvcrt is not None:
            deadline = time.monotonic() + 10.0
            while True:
                try:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("timed out waiting for fake_gh lock")
                    time.sleep(0.02)
        yield
    finally:
        if locked and msvcrt is not None:
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        f.close()


def _load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp")
    tmp.write_text(json.dumps(obj, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _append_call(base: Path, login: str, method: str, path: str, status: int) -> None:
    rec = {"ts": time.time(), "login": login, "method": method, "path": path, "status": status}
    with (base / "calls.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


def _etag_for(obj) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f'"{hashlib.sha1(raw).hexdigest()}"'


def _etag_matches(sent: str | None, current: str) -> bool:
    if not sent:
        return False
    norm = lambda s: s.strip().removeprefix("W/").strip()
    return norm(sent) == norm(current)


def _parse_args(argv: list[str]) -> tuple[str, str, bool, dict[str, str], str | None]:
    """Parse `gh api` arguments flexibly."""
    args = list(argv)
    if args and args[0] == "api":
        args = args[1:]
    method: str | None = None
    include_headers = False
    headers: dict[str, str] = {}
    input_src: str | None = None
    endpoint: str = ""
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--method", "-X") and i + 1 < len(args):
            method = args[i + 1].upper()
            i += 2
        elif a.startswith("--method="):
            method = a.split("=", 1)[1].upper()
            i += 1
        elif a in ("-i", "--include"):
            include_headers = True
            i += 1
        elif a in ("-H", "--header") and i + 1 < len(args):
            k, _, v = args[i + 1].partition(":")
            if k.strip():
                headers[k.strip().lower()] = v.strip()
            i += 2
        elif a.startswith("--header="):
            k, _, v = a.split("=", 1)[1].partition(":")
            if k.strip():
                headers[k.strip().lower()] = v.strip()
            i += 1
        elif a == "--input" and i + 1 < len(args):
            input_src = args[i + 1]
            i += 2
        elif a.startswith("--input="):
            input_src = a.split("=", 1)[1]
            i += 1
        elif a.startswith("-"):
            # Ignore unknown flags without crashing
            i += 1
        else:
            if not endpoint:
                endpoint = a
            i += 1
    if method is None:
        method = "POST" if input_src is not None else "GET"
    if endpoint and not endpoint.startswith("/"):
        endpoint = "/" + endpoint
    return method, endpoint, include_headers, headers, input_src


def _read_body(input_src: str | None) -> dict:
    if input_src is None:
        return {}
    if input_src == "-":
        raw = sys.stdin.read()
    else:
        raw = Path(input_src).read_text(encoding="utf-8")
    raw = raw.strip()
    return json.loads(raw) if raw else {}


def _paginate(items: list, query: dict[str, list[str]], default_per_page: int) -> tuple[list, int, int, bool]:
    try:
        per_page = max(1, min(100, int((query.get("per_page") or [str(default_per_page)])[0])))
    except ValueError:
        per_page = default_per_page
    try:
        page = max(1, int((query.get("page") or ["1"])[0]))
    except ValueError:
        page = 1
    start = (page - 1) * per_page
    chunk = items[start : start + per_page]
    has_more = start + per_page < len(items)
    return chunk, page, per_page, has_more


def _emit(
    include_headers: bool,
    status: int,
    data,
    extra_headers: dict[str, str] | None = None,
) -> int:
    reason = HTTP_REASONS.get(status, "OK")
    out_headers = {"Content-Type": "application/json; charset=utf-8"}
    if extra_headers:
        out_headers.update(extra_headers)
    if include_headers:
        lines = [f"HTTP/1.1 {status} {reason}"]
        for k, v in out_headers.items():
            lines.append(f"{k}: {v}")
        lines.append("")
        sys.stdout.write("\n".join(lines) + "\n")
    if status not in (204, 304) and data is not None:
        sys.stdout.write(json.dumps(data) + "\n")
    sys.stdout.flush()
    if status >= 400:
        msg = data.get("message", reason) if isinstance(data, dict) else reason
        sys.stderr.write(f"gh: {msg} (HTTP {status})\n")
        sys.stderr.flush()
        return 1
    return 0


def _handle(
    base: Path,
    login: str,
    method: str,
    endpoint: str,
    req_headers: dict[str, str],
    body: dict,
) -> tuple[int, object, dict[str, str]]:
    parsed = urllib.parse.urlsplit(endpoint)
    route = parsed.path
    query = urllib.parse.parse_qs(parsed.query)
    if_none_match = req_headers.get("if-none-match")

    # 1. GET /user
    if route == "/user" and method == "GET":
        return 200, {"login": login}, {}

    # Repo-scoped routes
    m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/(.*)", route)
    if not m:
        return 404, {"message": "Not Found"}, {}
    owner, repo, rest = m.group(1), m.group(2), m.group(3)
    repo_dir = base / "repos" / owner / repo
    issues_path = repo_dir / "issues.json"
    comments_path = repo_dir / "comments.json"
    pulls_path = repo_dir / "pulls.json"
    assoc_map = _load_json(base / "associations.json", {})
    if not isinstance(assoc_map, dict):
        assoc_map = {}

    def assoc_for(user_login: str) -> str:
        val = assoc_map.get(user_login)
        return str(val) if val else "MEMBER"

    def issues_disabled() -> bool:
        return (repo_dir / "issues_disabled").exists()

    # 2 & 3. /repos/{o}/{n}/issues
    if rest == "issues":
        if issues_disabled():
            return 410, {"message": "Issues are disabled for this repo"}, {}
        issues = _load_json(issues_path, [])
        if not isinstance(issues, list):
            issues = []
        if method == "GET":
            state_filter = (query.get("state") or ["open"])[0]
            if state_filter != "all":
                filtered = [it for it in issues if it.get("state", "open") == state_filter]
            else:
                filtered = list(issues)
            chunk, _, _, _ = _paginate(filtered, query, 100)
            etag = _etag_for(chunk)
            if _etag_matches(if_none_match, etag):
                return 304, None, {"ETag": etag}
            return 200, chunk, {"ETag": etag}
        if method == "POST":
            next_num = max((int(it.get("number", 0)) for it in issues), default=0) + 1
            now = _iso_now()
            issue = {
                "number": next_num,
                "title": str(body.get("title", "")),
                "body": str(body.get("body", "")),
                "state": "open",
                "html_url": f"https://github.com/{owner}/{repo}/issues/{next_num}",
                "user": {"login": login},
                "created_at": now,
                "updated_at": now,
            }
            issues.append(issue)
            _save_json(issues_path, issues)
            return 201, issue, {}
        return 404, {"message": "Not Found"}, {}

    # 4 & 5. /repos/{o}/{n}/issues/{num}/comments
    mc = re.fullmatch(r"issues/(\d+)/comments", rest)
    if mc:
        if issues_disabled():
            return 410, {"message": "Issues are disabled for this repo"}, {}
        issue_num = int(mc.group(1))
        comments = _load_json(comments_path, [])
        if not isinstance(comments, list):
            comments = []
        if method == "GET":
            matched = []
            for c in comments:
                if not isinstance(c, dict):
                    continue
                c_num = c.get("issue_number")
                if c_num is None:
                    # Tolerate externally planted comments omitting issue_number (assume issue 1)
                    if issue_num != 1:
                        continue
                elif int(c_num) != issue_num:
                    continue
                item = dict(c)
                c_login = (item.get("user") or {}).get("login") or ""
                if not item.get("author_association"):
                    item["author_association"] = assoc_for(c_login)
                matched.append(item)
            chunk, page, per_page, has_more = _paginate(matched, query, 100)
            etag = _etag_for(chunk)
            hdrs = {"ETag": etag}
            if has_more:
                hdrs["Link"] = (
                    f'<https://api.github.com/repos/{owner}/{repo}/issues/{issue_num}/comments'
                    f'?per_page={per_page}&page={page + 1}>; rel="next"'
                )
            if _etag_matches(if_none_match, etag):
                return 304, None, {"ETag": etag}
            return 200, chunk, hdrs
        if method == "POST":
            next_id = max((int(c.get("id", 0)) for c in comments if isinstance(c, dict)), default=0) + 1
            now = _iso_now()
            comment = {
                "id": next_id,
                "issue_number": issue_num,
                "body": str(body.get("body", "")),
                "user": {"login": login},
                "author_association": assoc_for(login),
                "html_url": f"https://github.com/{owner}/{repo}/issues/{issue_num}#issuecomment-{next_id}",
                "created_at": now,
                "updated_at": now,
            }
            comments.append(comment)
            _save_json(comments_path, comments)
            return 201, comment, {}
        return 404, {"message": "Not Found"}, {}

    # 6 & 7. /repos/{o}/{n}/issues/comments/{id}
    mid = re.fullmatch(r"issues/comments/(\d+)", rest)
    if mid:
        cid = int(mid.group(1))
        comments = _load_json(comments_path, [])
        if not isinstance(comments, list):
            comments = []
        idx = next(
            (i for i, c in enumerate(comments) if isinstance(c, dict) and int(c.get("id", -1)) == cid),
            None,
        )
        if idx is None:
            return 404, {"message": "Not Found"}, {}
        if method == "PATCH":
            comment = dict(comments[idx])
            if "body" in body:
                comment["body"] = str(body["body"])
            comment["updated_at"] = _iso_now()
            comments[idx] = comment
            _save_json(comments_path, comments)
            return 200, comment, {}
        if method == "DELETE":
            comments.pop(idx)
            _save_json(comments_path, comments)
            return 204, None, {}
        return 404, {"message": "Not Found"}, {}

    # 8. GET /repos/{o}/{n}/pulls
    if rest == "pulls" and method == "GET":
        pulls = _load_json(pulls_path, [])
        if not isinstance(pulls, list):
            pulls = []
        state_filter = (query.get("state") or ["open"])[0]
        if state_filter != "all":
            filtered = [pr for pr in pulls if pr.get("state", "open") == state_filter]
        else:
            filtered = list(pulls)
        chunk, _, _, _ = _paginate(filtered, query, 50)
        etag = _etag_for(chunk)
        if _etag_matches(if_none_match, etag):
            return 304, None, {"ETag": etag}
        return 200, chunk, {"ETag": etag}

    return 404, {"message": "Not Found"}, {}


def main(argv: list[str] | None = None) -> int:
    raw_dir = os.environ.get("FAKE_GH_DIR", "").strip()
    if not raw_dir:
        sys.stderr.write("fake_gh: FAKE_GH_DIR is not set\n")
        return 1
    base = Path(raw_dir)
    login = os.environ.get("FAKE_GH_LOGIN", "").strip()
    method, endpoint, include_headers, req_headers, input_src = _parse_args(
        sys.argv[1:] if argv is None else argv
    )

    if not login:
        with _dir_lock(base):
            _append_call(base, "", method, endpoint, 0)
        sys.stderr.write("To get started with GitHub CLI, please run:  gh auth login\n")
        return 1

    try:
        body = _read_body(input_src)
    except Exception as ex:
        with _dir_lock(base):
            _append_call(base, login, method, endpoint, 400)
        return _emit(include_headers, 400, {"message": f"invalid JSON body: {ex}"})

    with _dir_lock(base):
        status, data, extra_headers = _handle(base, login, method, endpoint, req_headers, body)
        _append_call(base, login, method, endpoint, status)
    return _emit(include_headers, status, data, extra_headers)


if __name__ == "__main__":
    raise SystemExit(main())
