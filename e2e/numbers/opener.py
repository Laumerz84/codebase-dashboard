"""Known-numbers check for opener.open_target and live.snapshot (CONTRACTS 10, R13, R38, R40, W20-10..12)."""
from __future__ import annotations

import os
import re
import shutil
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

E2E_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = E2E_DIR.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))
if str(E2E_DIR) not in sys.path:
    sys.path.insert(0, str(E2E_DIR))

from codestats import live, opener, scanner, settings, store
from make_fixture import commit, new_repo, py, run_git, write

BRAVE_PATH = r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"


def _enc_project(root: Path) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", str(root.resolve()))


def _set_git_meta_mtime(root: Path, ts: float) -> None:
    """Backdate .git/HEAD and .git/index (following gitdir: for worktrees) so a clean test repo is idle."""
    dot_git = root / ".git"
    if dot_git.is_dir():
        git_dir = dot_git
    elif dot_git.is_file():
        first = dot_git.read_text(encoding="utf-8", errors="replace").splitlines()[0].strip()
        if first.lower().startswith("gitdir:"):
            git_dir = (root / first[7:].strip()).resolve()
        else:
            return
    else:
        return
    for name in ("HEAD", "index"):
        p = git_dir / name
        if p.exists():
            os.utime(p, (ts, ts))


def _test_opener(eq, tmp: Path) -> None:
    data_dir = tmp / "opener_data"
    os.environ["CODESTATS_DATA"] = str(data_dir)
    os.environ["CODESTATS_DRY_OPEN"] = "1"

    when = datetime.now() - timedelta(hours=2)

    # 1. Repo with HTTPS GitHub origin and a worktree outside root
    repo_gh = new_repo(tmp / "repo-gh").resolve()
    write(repo_gh / "src" / "app.py", py(3, [], 0))
    write(repo_gh / "src" / "sub" / "mod.py", py(2, [], 0))
    write(repo_gh / "README.md", "# demo\n")
    commit(repo_gh, "initial", when=when)
    run_git(repo_gh, "remote", "add", "origin", "https://github.com/acme/demo-repo.git")
    wt_dir = (tmp / "repo-gh-wt").resolve()
    run_git(repo_gh, "worktree", "add", "-q", "-b", "wt-branch", str(wt_dir))

    store.remember(str(repo_gh))
    cid_gh = store.codebase_id(str(repo_gh))
    core_gh = scanner.scan(repo_gh)
    store.save_json(cid_gh, "core", core_gh)

    # 2. Repo with SSH GitHub origin and detached HEAD
    repo_ssh = new_repo(tmp / "repo-ssh").resolve()
    write(repo_ssh / "app.py", py(2, [], 0))
    commit(repo_ssh, "init", when=when)
    run_git(repo_ssh, "remote", "add", "origin", "git@github.com:acme/ssh-repo.git")
    run_git(repo_ssh, "checkout", "-q", "--detach", "HEAD")

    store.remember(str(repo_ssh))
    cid_ssh = store.codebase_id(str(repo_ssh))
    core_ssh = scanner.scan(repo_ssh)
    store.save_json(cid_ssh, "core", core_ssh)

    # 3. Repo with no remote
    repo_local = new_repo(tmp / "repo-local").resolve()
    write(repo_local / "only.py", py(1, [], 0))
    commit(repo_local, "init", when=when)
    store.remember(str(repo_local))
    cid_local = store.codebase_id(str(repo_local))
    store.save_json(cid_local, "core", scanner.scan(repo_local))

    # 4. Non-git folder
    plain_dir = (tmp / "plain-open").resolve()
    write(plain_dir / "notes.txt", "hello\n")
    store.remember(str(plain_dir))
    cid_plain = store.codebase_id(str(plain_dir))
    store.save_json(cid_plain, "core", scanner.scan(plain_dir))

    # 5. Missing folder in recent.json
    missing_dir = (tmp / "does-not-exist").resolve()
    store.remember(str(missing_dir))
    cid_missing = store.codebase_id(str(missing_dir))

    # Outside file for traversal refusal tests
    outside = (tmp / "outside.txt").resolve()
    write(outside, "nope\n")

    expected_code = shutil.which("code") or "code"
    expected_browser = BRAVE_PATH if Path(BRAVE_PATH).is_file() else "webbrowser"

    # folder: root and subfolder
    r = opener.open_target(cid_gh, "folder")
    eq("opener folder root ok", (r.get("ok"), r.get("error")), (True, None))
    eq("opener folder root cmd", r.get("command"), ["explorer.exe", str(repo_gh)])

    r = opener.open_target(cid_gh, "folder", "src")
    eq("opener folder sub ok", (r.get("ok"), r.get("error")), (True, None))
    eq("opener folder sub cmd", r.get("command"), ["explorer.exe", str(repo_gh / "src")])

    # reveal: file and empty-path refusal
    r = opener.open_target(cid_gh, "reveal", "src/app.py")
    eq("opener reveal file ok", (r.get("ok"), r.get("error")), (True, None))
    eq("opener reveal file cmd", r.get("command"), ["explorer.exe", "/select,", str(repo_gh / "src" / "app.py")])

    r = opener.open_target(cid_gh, "reveal", "")
    eq("opener reveal empty refused", (r.get("ok"), r.get("command")), (False, []))

    # editor: root, file (--goto absolute path), and custom editor resolved via shutil.which (R13)
    r = opener.open_target(cid_gh, "editor")
    eq("opener editor root ok", (r.get("ok"), r.get("error")), (True, None))
    eq("opener editor root cmd", r.get("command"), [expected_code, str(repo_gh)])

    r = opener.open_target(cid_gh, "editor", "src/app.py")
    eq("opener editor file ok", (r.get("ok"), r.get("error")), (True, None))
    eq("opener editor file cmd", r.get("command"), [expected_code, str(repo_gh), "--goto", str(repo_gh / "src" / "app.py")])

    notepad_which = shutil.which("notepad.exe")
    if notepad_which:
        settings.save({"editor": "notepad.exe"})
        r = opener.open_target(cid_gh, "editor")
        eq("opener editor which resolved", (r.get("ok"), r.get("command")), (True, [notepad_which, str(repo_gh)]))
        settings.save({"editor": "code"})

    # terminal
    r = opener.open_target(cid_gh, "terminal")
    eq("opener terminal ok", (r.get("ok"), r.get("error")), (True, None))
    eq("opener terminal cmd", r.get("command"), ["wt.exe", "-d", str(repo_gh)])

    # github: HTTPS root, HTTPS file, SSH detached HEAD, missing origin, non-git
    r = opener.open_target(cid_gh, "github")
    eq("opener github root ok", (r.get("ok"), r.get("error")), (True, None))
    eq("opener github root cmd", r.get("command"), [expected_browser, "https://github.com/acme/demo-repo"])

    r = opener.open_target(cid_gh, "github", "src/app.py")
    eq("opener github file ok", (r.get("ok"), r.get("error")), (True, None))
    eq("opener github file cmd", r.get("command"), [expected_browser, "https://github.com/acme/demo-repo/blob/main/src/app.py"])

    orig_brave = opener.BRAVE_PATH
    try:
        opener.BRAVE_PATH = str(tmp / "no-such-brave.exe")
        r = opener.open_target(cid_gh, "github")
        eq("opener github webbrowser fallback", (r.get("ok"), r.get("command")), (True, ["webbrowser", "https://github.com/acme/demo-repo"]))
    finally:
        opener.BRAVE_PATH = orig_brave

    r = opener.open_target(cid_ssh, "github", "app.py")
    eq("opener github ssh detached ok", (r.get("ok"), r.get("error")), (True, None))
    eq("opener github ssh detached cmd", r.get("command"), [expected_browser, "https://github.com/acme/ssh-repo/blob/main/app.py"])

    r = opener.open_target(cid_local, "github")
    eq("opener github no-remote refused", (r.get("ok"), r.get("command")), (False, []))

    r = opener.open_target(cid_plain, "github")
    eq("opener github non-git refused", (r.get("ok"), r.get("command")), (False, []))

    # Worktree paths (R13): exact worktree path allowed for folder, editor, terminal ONLY
    wt_saved = core_gh["git"]["worktrees"][0][0]
    r = opener.open_target(cid_gh, "folder", wt_saved)
    eq("opener worktree folder ok", (r.get("ok"), r.get("command")), (True, ["explorer.exe", str(wt_dir)]))

    r = opener.open_target(cid_gh, "editor", wt_saved)
    eq("opener worktree editor ok", (r.get("ok"), r.get("command")), (True, [expected_code, str(wt_dir)]))

    r = opener.open_target(cid_gh, "terminal", wt_saved)
    eq("opener worktree terminal ok", (r.get("ok"), r.get("command")), (True, ["wt.exe", "-d", str(wt_dir)]))

    r = opener.open_target(cid_gh, "reveal", wt_saved)
    eq("opener worktree reveal refused", (r.get("ok"), r.get("command")), (False, []))

    r = opener.open_target(cid_gh, "github", wt_saved)
    eq("opener worktree github refused", (r.get("ok"), r.get("command")), (False, []))

    # Refusals: traversal, non-exact worktree child, absolute outside, unknown kind, unknown cid, missing root
    r = opener.open_target(cid_gh, "reveal", "../outside.txt")
    eq("opener traversal refused", (r.get("ok"), r.get("command")), (False, []))

    r = opener.open_target(cid_gh, "editor", "../repo-gh-wt/src/app.py")
    eq("opener worktree child refused", (r.get("ok"), r.get("command")), (False, []))

    r = opener.open_target(cid_gh, "reveal", str(outside))
    eq("opener abs outside refused", (r.get("ok"), r.get("command")), (False, []))

    r = opener.open_target(cid_gh, "launch")
    eq("opener unknown kind refused", (r.get("ok"), r.get("command")), (False, []))

    r = opener.open_target("deadbeef0000", "folder")
    eq("opener unknown cid refused", (r.get("ok"), r.get("command")), (False, []))

    r = opener.open_target(cid_missing, "folder")
    eq("opener missing folder refused", (r.get("ok"), r.get("command")), (False, []))


def _test_live(eq, tmp: Path) -> None:
    data_dir = tmp / "live_data"
    projects_dir = tmp / "live_projects"
    projects_dir.mkdir(parents=True, exist_ok=True)
    os.environ["CODESTATS_DATA"] = str(data_dir)
    os.environ["CODESTATS_CLAUDE_PROJECTS"] = str(projects_dir)

    now = time.time()
    old_ts = round(now - 600.0)
    when = datetime.fromtimestamp(old_ts)

    # 1. Active git repo (1 uncommitted file modified now)
    repo_active = new_repo(tmp / "repo-active").resolve()
    write(repo_active / "a.py", py(2, [], 0))
    commit(repo_active, "init", when=when)
    _set_git_meta_mtime(repo_active, old_ts)
    dirty_file = repo_active / "dirty.txt"
    write(dirty_file, "in progress\n")
    dirty_mtime = dirty_file.stat().st_mtime

    # 2. Idle git repo (clean tree, backdated .git/HEAD and .git/index)
    repo_idle = new_repo(tmp / "repo-idle").resolve()
    write(repo_idle / "b.py", py(2, [], 0))
    commit(repo_idle, "init", when=when)
    _set_git_meta_mtime(repo_idle, old_ts)

    # 3. Idle git worktree (.git is a file pointing via gitdir:)
    wt_idle = (tmp / "repo-idle-wt").resolve()
    run_git(repo_idle, "worktree", "add", "-q", "-b", "wt-idle", str(wt_idle))
    _set_git_meta_mtime(wt_idle, old_ts)
    _set_git_meta_mtime(repo_idle, old_ts)

    # 4. Non-repo without active sessions
    plain_idle = (tmp / "plain-idle").resolve()
    write(plain_idle / "readme.txt", "idle\n")

    # 5. Non-repo with 1 active session (<180s) and 1 stale session (600s old)
    plain_sess = (tmp / "plain-sess").resolve()
    write(plain_sess / "readme.txt", "sess\n")
    sess_dir = projects_dir / _enc_project(plain_sess)
    sess_dir.mkdir(parents=True, exist_ok=True)
    fresh_sess = sess_dir / "s1.jsonl"
    stale_sess = sess_dir / "s2.jsonl"
    write(fresh_sess, '{"type":"user"}\n')
    write(stale_sess, '{"type":"user"}\n')
    os.utime(stale_sess, (old_ts, old_ts))
    fresh_mtime = fresh_sess.stat().st_mtime

    # 6. Missing folder in recent.json (must be omitted per W20-10)
    missing = (tmp / "live-missing").resolve()

    for p in (repo_active, repo_idle, wt_idle, plain_idle, plain_sess, missing):
        store.remember(str(p))

    cid_active = store.codebase_id(str(repo_active))
    cid_idle = store.codebase_id(str(repo_idle))
    cid_wt = store.codebase_id(str(wt_idle))
    cid_plain_idle = store.codebase_id(str(plain_idle))
    cid_plain_sess = store.codebase_id(str(plain_sess))
    cid_missing = store.codebase_id(str(missing))

    snap1 = live.snapshot()
    eq("live has at and codebases", set(snap1.keys()), {"at", "codebases"})
    cbs = snap1["codebases"]

    # Missing folder omitted
    eq("live missing omitted", cid_missing in cbs, False)

    # Active repo
    e_act = cbs.get(cid_active, {})
    eq("live active repo keys", set(e_act.keys()), {"name", "active", "last_change_ts", "changed_files", "sessions_active"})
    eq("live active repo values", (e_act.get("name"), e_act.get("active"), e_act.get("changed_files"), e_act.get("sessions_active")),
       ("repo-active", True, 1, 0))
    eq("live active repo last_change_ts", round(e_act.get("last_change_ts") or 0), round(dirty_mtime))

    # Idle repo
    e_idle = cbs.get(cid_idle, {})
    eq("live idle repo values", (e_idle.get("name"), e_idle.get("active"), e_idle.get("changed_files"), e_idle.get("sessions_active")),
       ("repo-idle", False, 0, 0))
    eq("live idle repo last_change_ts", round(e_idle.get("last_change_ts") or 0), round(old_ts))

    # Idle worktree (resolves gitdir:)
    e_wt = cbs.get(cid_wt, {})
    eq("live idle worktree values", (e_wt.get("name"), e_wt.get("active"), e_wt.get("changed_files"), e_wt.get("sessions_active")),
       ("repo-idle-wt", False, 0, 0))
    eq("live idle worktree last_change_ts", round(e_wt.get("last_change_ts") or 0), round(old_ts))

    # Non-repo without sessions
    e_pi = cbs.get(cid_plain_idle, {})
    eq("live plain idle values", (e_pi.get("name"), e_pi.get("active"), e_pi.get("changed_files"), e_pi.get("sessions_active"), e_pi.get("last_change_ts")),
       ("plain-idle", False, 0, 0, None))

    # Non-repo with 1 active session
    e_ps = cbs.get(cid_plain_sess, {})
    eq("live plain sess values", (e_ps.get("name"), e_ps.get("active"), e_ps.get("changed_files"), e_ps.get("sessions_active")),
       ("plain-sess", True, 0, 1))
    eq("live plain sess last_change_ts", round(e_ps.get("last_change_ts") or 0), round(fresh_mtime))

    # 20 s cache: modifying repo-idle immediately does not change cached snapshot
    write(repo_idle / "newly_dirty.txt", "cached\n")
    snap2 = live.snapshot()
    eq("live 20s cache at unchanged", snap2.get("at"), snap1.get("at"))
    eq("live 20s cache idle still 0", snap2["codebases"].get(cid_idle, {}).get("changed_files"), 0)


def run(eq, tmp: Path) -> None:
    saved_env = dict(os.environ)
    try:
        _test_opener(eq, tmp)
        _test_live(eq, tmp)
    finally:
        for k in list(os.environ.keys()):
            if k not in saved_env:
                del os.environ[k]
        os.environ.update(saved_env)


if __name__ == "__main__":
    import shutil as _shutil
    import tempfile

    _fails = 0

    def _eq(label: str, got, want) -> None:
        global _fails
        ok = got == want
        _fails += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {label}: {got!r}" + ("" if ok else f"  (expected {want!r})"))

    _tmp = Path(tempfile.mkdtemp(prefix="codestats-opener-"))
    try:
        run(_eq, _tmp)
    finally:
        _shutil.rmtree(_tmp, ignore_errors=True)
    print(f"\n{'ALL PASS' if not _fails else str(_fails) + ' FAILED'}")
    sys.exit(1 if _fails else 0)
