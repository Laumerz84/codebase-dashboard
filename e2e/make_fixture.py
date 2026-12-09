"""Builds throwaway folders with exactly known contents, for check_numbers.py and numbers/*.py.

    build(dest) -> dict of the numbers a scan of each folder must report

Fixtures built by build(dest):
- fx-git: 5 commits, 4 code-language files, 1 untracked notes.txt, no remote.
- fx-plain: non-git folder with node_modules and .hidden skipped.
- fx-ahead: git clone of fx-git (before notes.txt), +1 commit ("c6 local") on main,
  branch "feature" (+2 commits touching README.md), worktree dest/fx-ahead-wt on "wt-branch".

Helpers exported for e2e/numbers/*.py:
- write(path, text), py(code, comments, blank), js(code, blank), css(code)
- run_git(root, *args, when=None), new_repo(dest) -> Path, commit(root, message, when=None) -> None
  (when accepts datetime, Unix timestamp int/float, or None; R30).

Every expected number comes from the counts declared below, never from the scanner.
Always build under tempfile.mkdtemp(): a folder inside another git repository would
be seen as part of that repository.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

# days ago -> what the commit changes. Commit 1 adds every file.
COMMIT_DAYS_AGO = [40, 10, 3, 2, 1]


def py(code: int, comments: list[str], blank: int) -> str:
    return "\n".join([f"# {c}" for c in comments] + [f"x{i} = {i}" for i in range(code)] + [""] * blank) + "\n"


def js(code: int, blank: int) -> str:  # 5 comment lines: 3 line comments + a 2-line block
    return "\n".join(["// one", "// two", "// three", "/* block start", "block end */"]
                     + [f"let v{i} = {i};" for i in range(code)] + [""] * blank) + "\n"


def css(code: int) -> str:  # 2 comment lines (one block), 1 blank
    return "\n".join(["/* theme", "colours */", ""] + [f".c{i}{{color:red}}" for i in range(code)]) + "\n"


APP_COMMENTS = ["TODO: first", "TODO: second", "FIXME: third", "plain", "plain", "plain"]  # 6 comments


def write(path: Path | str, text: str | bytes) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        p.write_bytes(text)
    else:
        p.write_text(text, encoding="utf-8", newline="\n")


def _format_git_date(when: datetime | int | float) -> str:
    if isinstance(when, (int, float)):
        return datetime.fromtimestamp(when).astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")
    if when.tzinfo is not None:
        return when.strftime("%Y-%m-%dT%H:%M:%S%z")
    return when.strftime("%Y-%m-%dT%H:%M:%S")


def run_git(root: Path | str, *args: str, when: datetime | int | float | None = None) -> None:
    env = dict(os.environ)
    if when is not None:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = _format_git_date(when)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=env, creationflags=flags)


def _configure_repo(root: Path) -> None:
    for k, v in (
        ("user.name", "Fixture"),
        ("user.email", "fixture@example.invalid"),
        ("core.autocrlf", "false"),
        ("commit.gpgsign", "false"),
    ):
        run_git(root, "config", k, v)


def new_repo(dest: Path | str) -> Path:
    root = Path(dest)
    root.mkdir(parents=True, exist_ok=True)
    run_git(root, "init", "-q", "-b", "main")
    _configure_repo(root)
    return root


def commit(root: Path | str, message: str, when: datetime | int | float | None = None) -> None:
    p = Path(root)
    run_git(p, "add", "-A")
    run_git(p, "commit", "-q", "-m", message, when=when)


def build(dest: Path | str) -> dict:
    dest = Path(dest)
    now = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
    whens = [now - timedelta(days=d) for d in COMMIT_DAYS_AGO]

    # ---- fx-git: a repository with 5 commits and one untracked file
    g = new_repo(dest / "fx-git")
    write(g / ".gitignore", "ignored/\n")
    write(g / "ignored" / "skip.py", py(5, [], 0))                 # ignored by git: never counted
    write(g / "src" / "app.py", py(10, APP_COMMENTS, 4))            # grows to 40 code lines
    write(g / "src" / "util.js", js(10, 3))                         # grows to 20 code lines
    write(g / "src" / "ui" / "style.css", css(12))
    write(g / "tests" / "test_app.py", py(15, ["a test"], 2))
    write(g / "README.md", "\n".join(f"line {i}" for i in range(8)) + "\n")
    write(g / "data" / "big.bin", b"\0\1\2" * 1000)
    write(g / "requirements.txt", "requests>=2\nflask\n# note\n")
    write(g / "package.json", json.dumps({"dependencies": {"a": "1", "b": "1"}, "devDependencies": {"c": "1"}}, indent=1) + "\n")
    commit(g, "c1 add everything", when=whens[0])
    write(g / "src" / "app.py", py(20, APP_COMMENTS, 4))
    run_git(g, "commit", "-q", "-am", "c2 app", when=whens[1])
    write(g / "src" / "app.py", py(30, APP_COMMENTS, 4)); write(g / "src" / "util.js", js(15, 3))
    run_git(g, "commit", "-q", "-am", "c3 app and util", when=whens[2])
    write(g / "src" / "app.py", py(40, APP_COMMENTS, 4))
    run_git(g, "commit", "-q", "-am", "c4 app", when=whens[3])
    write(g / "src" / "util.js", js(20, 3))
    run_git(g, "commit", "-q", "-am", "c5 util", when=whens[4])

    # ---- fx-ahead: clone of fx-git before notes.txt is written, with local/unpushed/branch/worktree state
    # Built via copytree + native git ref/remote commands (equivalent to git clone, without spawning MSYS sh.exe).
    a = dest / "fx-ahead"
    shutil.copytree(g, a, ignore=shutil.ignore_patterns("ignored"))
    _configure_repo(a)
    run_git(a, "remote", "add", "origin", str(g))
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    head = subprocess.run(
        ["git", "-C", str(a), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True, creationflags=flags,
    ).stdout.strip()
    run_git(a, "update-ref", "refs/remotes/origin/main", head)
    run_git(a, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    run_git(a, "branch", "--set-upstream-to=origin/main", "main")
    write(a / "src" / "util.js", js(21, 3))
    commit(a, "c6 local", when=now - timedelta(hours=12))
    run_git(a, "checkout", "-q", "-b", "feature")
    readme_lines = [f"line {i}" for i in range(8)]
    readme_lines.append("feature line 1")
    write(a / "README.md", "\n".join(readme_lines) + "\n")
    commit(a, "feature 1", when=now - timedelta(hours=6))
    readme_lines.append("feature line 2")
    write(a / "README.md", "\n".join(readme_lines) + "\n")
    commit(a, "feature 2", when=now - timedelta(hours=3))
    run_git(a, "checkout", "-q", "main")
    wt = dest / "fx-ahead-wt"
    run_git(a, "worktree", "add", "-q", "-b", "wt-branch", str(wt))

    # Finish fx-git with its 1 untracked file
    write(g / "notes.txt", "untracked\nfile\n")                     # 1 uncommitted file

    counted = [".gitignore", "src/app.py", "src/util.js", "src/ui/style.css", "tests/test_app.py", "README.md",
               "data/big.bin", "requirements.txt", "package.json", "notes.txt"]
    weekday = [0] * 7
    for w in whens:
        weekday[w.weekday()] += 1
    git_expected = {
        "is_git": True, "n_files": 10, "bytes": sum((g / p).stat().st_size for p in counted),
        "loc": 40 + 20 + 12 + 15,                     # 87 code lines in code languages
        "comments": 6 + 5 + 2 + 1,                    # 14
        "code_lines_total": 50 + 28 + 15 + 18,        # 111 lines of any kind in code-language files
        "langs": {"Python": (2, 55, 7, 6), "JavaScript": (1, 20, 5, 3), "CSS": (1, 12, 2, 1)},  # files, code, comment, blank
        "markdown_lines": 8, "src": (3, 72), "test": (1, 15), "test_ratio": 0.208,
        "todo_total": 3, "todo_kinds": {"TODO": 2, "FIXME": 1}, "deps_total": 5,
        "commits_total": 5, "commits_26w": 5, "branch": "main", "dirty": 1,
        "churn": {"src/app.py": 4, "src/util.js": 3}, "weekday": weekday, "top_hotspot": "src/app.py",
    }

    # ---- fx-plain: not a repository; skipped folders must not count
    p = dest / "fx-plain"
    write(p / "main.py", py(5, ["c"], 1))
    write(p / "node_modules" / "x" / "index.js", js(9, 0))
    write(p / ".hidden" / "secret.py", py(7, [], 0))
    plain_expected = {"is_git": False, "n_files": 1, "loc": 5, "comments": 1, "todo_total": 0}

    ahead_expected = {
        "is_git": True,
        "has_remote": True,
        "upstream": "origin/main",
        "ahead": 1,
        "behind": 0,
        "unpushed_subjects": ["c6 local"],
        "default_branch": "main",
        "branch": "main",
        "branches": [
            ("feature", False, 2),
            ("main", True, 0),
            ("wt-branch", False, 0),
        ],
        "worktrees": ["wt-branch"],
        "dirty": 0,
    }
    return {"fx-git": git_expected, "fx-plain": plain_expected, "fx-ahead": ahead_expected}
