"""Safe open-in target resolver and launcher (CONTRACTS 10, R13, R38, R40).

Target and command rules (approved W20-11, R13, R38):
- open_target(cid, kind, path="") -> {"ok": bool, "error": str | None, "command": list[str]}.
- Success returns {"ok": True, "error": None, "command": [...]}; failure returns {"ok": False, "error": str, "command": []}.
- Valid kinds: folder, reveal, editor, terminal, github.
- cid must exist in store.root_for(cid) and its folder must exist on disk.
- Worktrees (R13): an exact worktree path from core["git"]["worktrees"] is allowed for folder, editor, terminal only
  (and becomes the target folder). All other paths must resolve inside root.
- folder: ["explorer.exe", str(root/path)] if path is a directory inside root (or worktree), else ["explorer.exe", str(root)].
- reveal: ["explorer.exe", "/select,", str(abs_target)]; refuses empty path or root itself.
- editor: resolves settings["editor"] (default "code") via shutil.which (R13); [resolved, str(dest)] for root/dir/worktree,
  or [resolved, str(root), "--goto", str(abs_target)] for a file inside root.
- terminal: ["wt.exe", "-d", str(dest)].
- github: uses codestats.lobby.gh.repo_of(core) (R38); refuses missing/non-GitHub origin; adds /blob/<branch>/<path>
  for a file (branch falls back to default_branch or "main" when detached); uses BRAVE_PATH when present, else ["webbrowser", url].
- CODESTATS_DRY_OPEN=1 returns the command without running anything. Never uses shell=True.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from urllib.parse import quote

from codestats import settings, store
from codestats.lobby import gh as lobby_gh

VALID_KINDS = frozenset({"folder", "reveal", "editor", "terminal", "github"})
WORKTREE_KINDS = frozenset({"folder", "editor", "terminal"})
BRAVE_PATH = r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"


def _fail(msg: str) -> dict:
    return {"ok": False, "error": msg, "command": []}


def _is_dry_open() -> bool:
    return os.environ.get("CODESTATS_DRY_OPEN", "").strip().lower() in ("1", "true", "yes")


def _match_worktree(core: dict | None, path: str) -> Path | None:
    if not path or not isinstance(core, dict):
        return None
    git_info = core.get("git")
    if not isinstance(git_info, dict):
        return None
    worktrees = git_info.get("worktrees")
    if not isinstance(worktrees, list) or not worktrees:
        return None
    try:
        raw_p = Path(path)
        if not raw_p.is_absolute():
            return None
        cand = raw_p.resolve()
    except (OSError, ValueError):
        return None

    for entry in worktrees:
        if not isinstance(entry, (list, tuple)) or not entry or not isinstance(entry[0], str):
            continue
        try:
            wt_p = Path(entry[0]).resolve()
        except (OSError, ValueError):
            continue
        if cand == wt_p:
            return wt_p
    return None


def _build_github_url(core: dict | None, rel_posix: str) -> tuple[str | None, str | None]:
    repo = lobby_gh.repo_of(core)
    if not repo or len(repo) != 2:
        return None, "Not a GitHub repository."
    owner, name = repo
    if not owner or not name:
        return None, "Not a GitHub repository."

    url = f"https://github.com/{quote(str(owner), safe='')}/{quote(str(name), safe='')}"
    if rel_posix:
        git_info = core.get("git") if isinstance(core, dict) and isinstance(core.get("git"), dict) else {}
        branch = str(git_info.get("branch") or "").strip()
        if not branch:
            branch = str(git_info.get("default_branch") or "").strip() or "main"
        url = f"{url}/blob/{quote(branch, safe='/')}/{quote(rel_posix, safe='/')}"

    if not url.startswith("https://github.com/"):
        return None, "Not a GitHub repository."
    return url, None


def open_target(cid: str, kind: str, path: str = "") -> dict:
    """Validate and open a codebase root, file, or known worktree in Explorer, editor, terminal, or GitHub."""
    if not isinstance(kind, str) or kind not in VALID_KINDS:
        return _fail("Unknown open action.")
    if not isinstance(cid, str) or not cid:
        return _fail("Unknown codebase.")
    if not isinstance(path, str) or "\x00" in path:
        return _fail("Invalid path.")

    root_str = store.root_for(cid)
    if root_str is None:
        return _fail("Unknown codebase.")

    try:
        root = Path(root_str).resolve()
        if not root.is_dir():
            return _fail("Codebase folder does not exist.")
    except (OSError, ValueError):
        return _fail("Codebase folder does not exist.")

    core = store.load_scan(cid)
    is_worktree = False
    rel_posix = ""
    target = root

    if path:
        wt_match = _match_worktree(core, path)
        if wt_match is not None:
            if kind not in WORKTREE_KINDS:
                return _fail("That action is not available for an extra working folder.")
            try:
                if not wt_match.is_dir():
                    return _fail("Extra working folder does not exist.")
            except OSError:
                return _fail("Extra working folder does not exist.")
            is_worktree = True
            target = wt_match
        else:
            try:
                candidate = (root / path).resolve()
                if not candidate.is_relative_to(root):
                    return _fail("Path is outside the codebase folder.")
                rel = candidate.relative_to(root)
                rel_posix = "" if rel == Path(".") else rel.as_posix()
                target = candidate
            except (OSError, ValueError):
                return _fail("Path is outside the codebase folder.")

    effective_root = target if is_worktree else root

    if kind == "folder":
        try:
            dest = target if target.is_dir() else effective_root
        except OSError:
            dest = effective_root
        cmd = ["explorer.exe", str(dest)]

    elif kind == "reveal":
        if not rel_posix or target == root:
            return _fail("Select a file to reveal.")
        cmd = ["explorer.exe", "/select,", str(target)]

    elif kind == "editor":
        editor_cfg = str(settings.load().get("editor") or "code").strip() or "code"
        editor_bin = shutil.which(editor_cfg) or editor_cfg
        if is_worktree or not rel_posix or target == root:
            cmd = [editor_bin, str(effective_root)]
        else:
            try:
                is_dir = target.is_dir()
            except OSError:
                is_dir = False
            if is_dir:
                cmd = [editor_bin, str(target)]
            else:
                cmd = [editor_bin, str(root), "--goto", str(target)]

    elif kind == "terminal":
        cmd = ["wt.exe", "-d", str(effective_root)]

    else:  # kind == "github"
        url, err = _build_github_url(core, rel_posix)
        if err or not url:
            return _fail(err or "Not a GitHub repository.")
        if Path(BRAVE_PATH).is_file():
            cmd = [BRAVE_PATH, url]
        else:
            cmd = ["webbrowser", url]

    if _is_dry_open():
        return {"ok": True, "error": None, "command": cmd}

    try:
        if kind == "github" and cmd[0] == "webbrowser":
            webbrowser.open(cmd[1])
        else:
            kwargs: dict = {"close_fds": True}
            if sys.platform == "win32" and Path(cmd[0]).suffix.lower() in (".cmd", ".bat"):
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(cmd, **kwargs)
    except OSError as ex:
        return _fail(f"Could not launch: {ex}")

    return {"ok": True, "error": None, "command": cmd}
