"""Per-codebase summary card builder and view-time flag helper (CONTRACTS 5, R4, R30, R32).

Approved rules (R0b, R4, R30, R32):
- build(ctx, results) expects results as analyzers.run_all's status dict and reads analyzer
  data (such as health) from ctx.result("health").
- card["files"] is core["n_files"] (all files, matching store.summarize).
- Non-git defaults: week_commits=0, commits_365d=0, ai_commits_365d=0, dirty=0,
  has_remote=False; commits_26w/last_ts/branch/ahead/behind/origin/ai_share are None.
- Boolean flags (no_remote, not_git) use count 1 and since_ts None.
- git["stashes"] is an int (R30; lists are also accepted defensively).
- one_liner is read through codestats.brief.load(cid) inside try/except.
- view_flags(card, job_status, now) returns stored flags without "not_git", plus
  "missing", "scan_failed", and "stale_scan" (>= 7 days, when not missing), ordered to
  match PAGES 3.3.
"""
from __future__ import annotations

import time
from typing import Any

from codestats import store
from codestats.config import NOT_CODE
from codestats.context import ScanContext

_FLAG_ORDER: dict[str, int] = {
    "missing": 1,
    "scan_failed": 2,
    "unpushed": 3,
    "uncommitted": 4,
    "unmerged": 5,
    "worktrees": 6,
    "stashes": 7,
    "no_remote": 8,
    "behind": 9,
    "stale_scan": 10,
}


def _load_one_liner(cid: str) -> str:
    try:
        from codestats import brief

        loaded = brief.load(cid)
        if isinstance(loaded, dict):
            about = loaded.get("about")
            if isinstance(about, dict):
                data = about.get("data")
                if isinstance(data, dict) and isinstance(data.get("one_liner"), str):
                    return data["one_liner"]
    except Exception:
        pass
    return ""


def _build_flags(core: dict[str, Any]) -> list[list[Any]]:
    if not core.get("is_git"):
        return [["not_git", 1, None]]

    g = core.get("git") or {}
    flags: list[list[Any]] = []

    ahead = g.get("ahead")
    if isinstance(ahead, (int, float)) and ahead > 0:
        unpushed = g.get("unpushed") or []
        ts_vals = [u[2] for u in unpushed if isinstance(u, (list, tuple)) and len(u) >= 3 and u[2] is not None]
        flags.append(["unpushed", int(ahead), min(ts_vals) if ts_vals else None])

    dirty = g.get("dirty") or 0
    if dirty > 0:
        flags.append(["uncommitted", int(dirty), g.get("changes_ts")])

    default_branch = g.get("default_branch") or ""
    branches = g.get("branches") or []
    unmerged = [
        b for b in branches
        if isinstance(b, (list, tuple)) and len(b) >= 6 and not b[4] and b[0] != default_branch and (b[5] or 0) > 0
    ]
    if unmerged:
        ts_vals = [b[1] for b in unmerged if b[1] is not None]
        flags.append(["unmerged", len(unmerged), min(ts_vals) if ts_vals else None])

    worktrees = g.get("worktrees") or []
    if worktrees:
        ts_vals = [w[3] for w in worktrees if isinstance(w, (list, tuple)) and len(w) >= 4 and w[3] is not None]
        flags.append(["worktrees", len(worktrees), min(ts_vals) if ts_vals else None])

    raw_stashes = g.get("stashes")
    stashes_n = len(raw_stashes) if isinstance(raw_stashes, list) else int(raw_stashes or 0)
    if stashes_n > 0:
        flags.append(["stashes", stashes_n, None])

    if not g.get("has_remote"):
        flags.append(["no_remote", 1, None])

    behind = g.get("behind")
    if isinstance(behind, (int, float)) and behind > 0:
        flags.append(["behind", int(behind), None])

    return flags


def build(ctx: ScanContext, results: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build the compact per-codebase card saved as cache/<cid>/card.json."""
    core = ctx.core
    is_git = bool(core.get("is_git"))
    g = (core.get("git") or {}) if is_git else {}

    langs = core.get("langs") or {}
    loc = sum(int(v.get("code", 0)) for k, v in langs.items() if k not in NOT_CODE and isinstance(v, dict))
    src_lines = int((core.get("src") or {}).get("lines", 0))
    test_lines = int((core.get("test") or {}).get("lines", 0))
    test_ratio = round(test_lines / max(1, src_lines), 3)
    deps_total = sum(int(d[1]) for d in (core.get("deps") or []) if isinstance(d, (list, tuple)) and len(d) >= 2)

    scans = store.load_history(ctx.cid)
    if scans:
        spark = [s["loc"] for s in scans[-30:] if isinstance(s, dict) and "loc" in s]
        prev_loc = scans[-2].get("loc") if len(scans) >= 2 and isinstance(scans[-2], dict) else None
    else:
        spark = [loc]
        prev_loc = None

    health = ctx.result("health")
    if health is None and isinstance(results, dict):
        maybe = results.get("health")
        if isinstance(maybe, dict) and ("grade" in maybe or "score" in maybe):
            health = maybe
    grade = health.get("grade") if isinstance(health, dict) else None
    score = health.get("score") if isinstance(health, dict) else None

    commits_365d = 0
    ai_commits_365d = 0
    week_commits = 0
    ai_share: float | None = None
    if is_git:
        cutoff_365 = ctx.now - 365 * 86400
        cutoff_7 = ctx.now - 7 * 86400
        for c in ctx.commits:
            if not isinstance(c, dict):
                continue
            ts = c.get("ts")
            if not isinstance(ts, (int, float)):
                continue
            if ts >= cutoff_365:
                commits_365d += 1
                if c.get("ai"):
                    ai_commits_365d += 1
            if ts >= cutoff_7:
                week_commits += 1
        if commits_365d > 0:
            ai_share = round(ai_commits_365d / commits_365d, 4)

    return {
        "cid": ctx.cid,
        "name": core.get("name", ctx.root.name),
        "root": core.get("root", str(ctx.root)),
        "scanned_ts": core.get("scanned_ts", ctx.now),
        "is_git": is_git,
        "loc": loc,
        "files": int(core.get("n_files", 0)),
        "bytes": int(core.get("bytes", 0)),
        "test_ratio": test_ratio,
        "todos": int(core.get("todo_total", 0)),
        "deps": deps_total,
        "commits_26w": g.get("commits_26w") if is_git else None,
        "last_ts": g.get("last_ts") if is_git else None,
        "branch": g.get("branch") if is_git else None,
        "dirty": int(g.get("dirty") or 0) if is_git else 0,
        "ahead": g.get("ahead") if is_git else None,
        "behind": g.get("behind") if is_git else None,
        "has_remote": bool(g.get("has_remote")) if is_git else False,
        "origin": g.get("origin") if is_git else None,
        "spark": spark,
        "prev_loc": prev_loc,
        "grade": grade,
        "score": score,
        "ai_share": ai_share,
        "commits_365d": commits_365d,
        "ai_commits_365d": ai_commits_365d,
        "week_commits": week_commits,
        "flags": _build_flags(core),
        "one_liner": _load_one_liner(ctx.cid),
    }


def view_flags(
    card: dict[str, Any],
    job_status: dict[str, Any] | None = None,
    now: float | None = None,
) -> list[list[Any]]:
    """Return view-time loose-end flags for a card, excluding 'not_git' (R32).

    Adds 'missing', 'scan_failed', and 'stale_scan' (>= 7 days, when not missing)
    where they apply, ordered per PAGES 3.3.
    """
    now_ts = time.time() if now is None else float(now)
    out: list[list[Any]] = []
    if card.get("missing"):
        out.append(["missing", 1, card.get("scanned_ts")])
    if isinstance(job_status, dict) and job_status.get("state") == "error":
        out.append(["scan_failed", 1, job_status.get("since")])
    for f in card.get("flags") or []:
        if isinstance(f, (list, tuple)) and len(f) >= 3 and f[0] != "not_git":
            out.append([f[0], f[1], f[2]])
    scanned_ts = card.get("scanned_ts")
    if isinstance(scanned_ts, (int, float)) and not card.get("missing"):
        age_days = int((now_ts - scanned_ts) // 86400)
        if age_days >= 7:
            out.append(["stale_scan", age_days, scanned_ts])
    out.sort(key=lambda item: _FLAG_ORDER.get(str(item[0]), 99))
    return out
