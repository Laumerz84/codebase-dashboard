"""Known-numbers and behavior checks for context.py, analyzers/__init__.py, and digest.py (W04).

All expected values are worked out from declared fixture inputs, never from the code under test.
"""
from __future__ import annotations

import os
import sys
import types
from pathlib import Path

from make_fixture import commit, new_repo, py, write


def _run_context_tests(eq, tmp: Path) -> None:
    from codestats import analyzers, digest, store
    from codestats.config import MAX_TEXT
    from codestats.context import ScanContext, load_per_file

    # ---- 1. ScanContext defaults, results seeding, read_text, git
    repo = new_repo(tmp / "repo")
    write(repo / "src" / "a.py", py(4, ["alpha"], 1))
    write(repo / "src" / "b.py", py(3, ["beta"], 0))
    write(repo / "src" / "c.js", "// js\nlet x = 1;\n")
    write(repo / "src" / "bin.py", b"\x00\x01\x02binary")
    write(repo / "src" / "huge.py", "x = 1\n" * (MAX_TEXT // 6 + 100))
    commit(repo, "init")

    cid = store.codebase_id(str(repo))
    core = {
        "id": cid,
        "root": str(repo),
        "name": repo.name,
        "scanned_at": "2026-12-08 12:00",
        "scanned_ts": 1_700_000_000.0,
        "is_git": True,
        "n_files": 5,
        "bytes": 1234,
        "langs": {
            "Python": {"files": 2, "code": 7, "comment": 2, "blank": 1},
            "JavaScript": {"files": 1, "code": 1, "comment": 1, "blank": 0},
        },
        "files": [
            ["src/a.py", "Python", 4, 1, 1, 50, 1, 0],
            ["src/b.py", "Python", 3, 1, 0, 40, 1, 0],
            ["src/c.js", "JavaScript", 1, 1, 0, 20, 1, 0],
            ["src/bin.py", "Python", 0, 0, 0, 9, 1, 0],
            ["src/huge.py", "Python", 0, 0, 0, MAX_TEXT + 600, 1, 0],
        ],
        "src": {"files": 3, "lines": 8},
        "test": {"files": 0, "lines": 0},
        "todo_total": 0,
        "deps": [],
    }
    now = 1_700_000_000.0
    ctx = ScanContext(repo, core, [], now=now, results={"seeded": {"v": 99}})

    eq("context default cid from core", ctx.cid, cid)
    eq("context explicit now", ctx.now, now)
    eq("context seeded result", ctx.result("seeded"), {"v": 99})
    eq("context missing result is None", ctx.result("missing"), None)

    a_text = ctx.read_text("src/a.py")
    eq("read_text reads valid file", a_text, py(4, ["alpha"], 1))
    eq("read_text missing file is None", ctx.read_text("no/such.py"), None)
    eq("read_text binary file is None", ctx.read_text("src/bin.py"), None)
    eq("read_text oversize file is None", ctx.read_text("src/huge.py"), None)
    eq("ctx.git branch", (ctx.git("branch", "--show-current") or "").strip(), "main")

    # ---- 2. per_file caching, edit invalidation, language filter, load_per_file
    calls: list[str] = []

    def count_lines_fn(path: str, text: str) -> int:
        calls.append(path)
        return len(text.splitlines())

    r1 = ctx.per_file("linecount", 1, count_lines_fn)
    eq("per_file first run call count", len(calls), 3)
    eq("per_file omits binary and huge", sorted(r1.keys()), ["src/a.py", "src/b.py", "src/c.js"])
    eq("per_file first run values", r1, {"src/a.py": 6, "src/b.py": 4, "src/c.js": 2})

    eq("load_per_file matching version", load_per_file(cid, "linecount", version=1), r1)
    eq("load_per_file default version", load_per_file(cid, "linecount"), r1)
    eq("load_per_file wrong version", load_per_file(cid, "linecount", version=2), {})
    eq("load_per_file missing name", load_per_file(cid, "does_not_exist"), {})

    # Unchanged second run: 0 calls
    calls.clear()
    ctx2 = ScanContext(repo, core, [], now=now)
    r2 = ctx2.per_file("linecount", 1, count_lines_fn)
    eq("per_file unchanged second run call count", len(calls), 0)
    eq("per_file unchanged second run values", r2, r1)

    # Edit one file: 1 call
    calls.clear()
    write(repo / "src" / "a.py", py(6, ["alpha"], 1))
    st = (repo / "src" / "a.py").stat()
    os.utime(repo / "src" / "a.py", ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
    ctx3 = ScanContext(repo, core, [], now=now)
    r3 = ctx3.per_file("linecount", 1, count_lines_fn)
    eq("per_file after one edit call count", len(calls), 1)
    eq("per_file edited path", calls, ["src/a.py"])
    eq("per_file updated value", r3["src/a.py"], 8)
    eq("per_file untouched cached value", r3["src/b.py"], 4)

    # Language filter
    calls.clear()
    r_py = ctx3.per_file("pyonly", 1, count_lines_fn, languages={"Python"})
    eq("per_file languages filter calls", sorted(calls), ["src/a.py", "src/b.py"])
    eq("per_file languages filter keys", sorted(r_py.keys()), ["src/a.py", "src/b.py"])

    # Version bump forces recompute
    calls.clear()
    ctx3.per_file("linecount", 2, count_lines_fn)
    eq("per_file version bump call count", len(calls), 3)

    # ---- 3. analyzers.ORDER and run_all isolation / error handling
    eq(
        "analyzers.ORDER",
        list(analyzers.ORDER),
        ["history", "tangle", "coupling", "duplicates", "imports", "secrets", "untested", "timelapse", "sessions", "health"],
    )

    mod_boom = types.ModuleType("codestats.analyzers._t_boom")
    mod_boom.NAME = "_t_boom"
    mod_boom.VERSION = 3

    def _boom_analyze(_ctx):
        raise RuntimeError("boom!")

    mod_boom.analyze = _boom_analyze

    mod_ok1 = types.ModuleType("codestats.analyzers._t_ok1")
    mod_ok1.NAME = "_t_ok1"
    mod_ok1.VERSION = 2
    mod_ok1.analyze = lambda _ctx: {"val": 42}

    mod_ok2 = types.ModuleType("codestats.analyzers._t_ok2")
    mod_ok2.NAME = "_t_ok2"
    mod_ok2.VERSION = 1
    mod_ok2.analyze = lambda c: {"saw_ok1": c.result("_t_ok1"), "saw_boom": c.result("_t_boom")}

    orig_order = list(analyzers.ORDER)
    injected = ["codestats.analyzers._t_boom", "codestats.analyzers._t_ok1", "codestats.analyzers._t_ok2"]
    sys.modules["codestats.analyzers._t_boom"] = mod_boom
    sys.modules["codestats.analyzers._t_ok1"] = mod_ok1
    sys.modules["codestats.analyzers._t_ok2"] = mod_ok2
    steps: list[str] = []
    try:
        analyzers.ORDER[:] = ["_t_missing", "_t_boom", "_t_ok1", "_t_ok2"]
        run_ctx = ScanContext(repo, core, [], now=now)
        res = analyzers.run_all(run_ctx, on_step=steps.append)
    finally:
        analyzers.ORDER[:] = orig_order
        for m in injected:
            sys.modules.pop(m, None)

    eq("run_all on_step order", steps, ["_t_missing", "_t_boom", "_t_ok1", "_t_ok2"])
    eq("run_all missing import ok False", res["_t_missing"]["ok"], False)
    eq("run_all raising analyzer ok False", res["_t_boom"]["ok"], False)
    eq("run_all next analyzer still runs", res["_t_ok1"]["ok"], True)
    eq("run_all ok2 sees ok1 and None for boom", run_ctx.result("_t_ok2"), {"saw_ok1": {"val": 42}, "saw_boom": None})

    saved_missing = store.load_json(cid, "_t_missing")
    eq("run_all missing import saved v=0", saved_missing["v"], 0)
    eq("run_all missing import saved data={}", saved_missing["data"], {})

    saved_boom = store.load_json(cid, "_t_boom")
    eq("run_all boom saved v=3", saved_boom["v"], 3)
    eq("run_all boom saved ok=False", saved_boom["ok"], False)
    eq("run_all boom saved data={}", saved_boom["data"], {})

    saved_ok1 = store.load_json(cid, "_t_ok1")
    eq("run_all ok1 saved v=2", saved_ok1["v"], 2)
    eq("run_all ok1 saved ok=True", saved_ok1["ok"], True)
    eq("run_all ok1 saved data", saved_ok1["data"], {"val": 42})

    # ---- 4. digest.build (git repo) + R4 + R32 view_flags
    git_cid = store.codebase_id(str(tmp / "digest-git"))
    # Seed history directly via store.record (two scans >1h apart)
    hist_dir = store.data_dir() / "history"
    hist_dir.mkdir(parents=True, exist_ok=True)
    import json
    (hist_dir / f"{git_cid}.json").write_text(
        json.dumps({
            "root": str(tmp / "digest-git"),
            "scans": [
                {"at": now - 7200, "label": "old", "loc": 80},
                {"at": now, "label": "now", "loc": 95},
            ],
        }),
        encoding="utf-8",
    )

    git_core = {
        "id": git_cid,
        "root": str(tmp / "digest-git"),
        "name": "digest-git",
        "scanned_at": "2026-12-08 12:00",
        "scanned_ts": now,
        "is_git": True,
        "n_files": 12,
        "bytes": 4096,
        "langs": {
            "Python": {"files": 4, "code": 95, "comment": 10, "blank": 5},
            "Markdown": {"files": 1, "code": 20, "comment": 0, "blank": 2},
        },
        "src": {"files": 3, "lines": 80},
        "test": {"files": 1, "lines": 15},
        "todo_total": 4,
        "deps": [("requirements.txt", 3, ["a", "b", "c"]), ("package.json", 2, ["x", "y"])],
        "git": {
            "commits_26w": 6,
            "last_ts": now - 3600,
            "branch": "main",
            "default_branch": "main",
            "dirty": 2,
            "changes_ts": now - 600,
            "ahead": 2,
            "behind": 1,
            "has_remote": True,
            "origin": "https://github.com/o/n.git",
            "unpushed": [["bbb", "second", now - 1000], ["aaa", "first", now - 2000]],
            "branches": [
                ["main", now - 3600, 2, 1, True, 0],
                ["feat-a", now - 50000, None, None, False, 3],
                ["feat-b", now - 90000, None, None, False, 1],
                ["merged", now - 100000, None, None, False, 0],
            ],
            "worktrees": [["G:/wt1", "wt-b", "ccc", now - 40000]],
            "stashes": 2,
        },
    }
    commits = [
        {"h": "c0", "ts": int(now - 400 * 86400), "author": "A", "helper": "Claude", "ai": True, "subject": "old", "files": []},
        {"h": "c1", "ts": int(now - 100 * 86400), "author": "A", "helper": "Claude", "ai": True, "subject": "y1", "files": []},
        {"h": "c2", "ts": int(now - 20 * 86400), "author": "A", "helper": "", "ai": False, "subject": "y2", "files": []},
        {"h": "c3", "ts": int(now - 2 * 86400), "author": "A", "helper": "Claude", "ai": True, "subject": "w1", "files": []},
        {"h": "c4", "ts": int(now - 1 * 86400), "author": "A", "helper": "", "ai": False, "subject": "w2", "files": []},
    ]
    dctx = ScanContext(tmp / "digest-git", git_core, commits, cid=git_cid, now=now, results={"health": {"score": 82, "grade": "B", "parts": []}})
    card = digest.build(dctx, {"health": {"ok": True, "seconds": 0.01, "error": None}})

    eq("digest cid", card["cid"], git_cid)
    eq("digest loc excludes Markdown", card["loc"], 95)
    eq("digest files uses n_files", card["files"], 12)
    eq("digest deps total", card["deps"], 5)
    eq("digest test_ratio", card["test_ratio"], 0.188)
    eq("digest spark", card["spark"], [80, 95])
    eq("digest prev_loc", card["prev_loc"], 80)
    eq("digest grade", card["grade"], "B")
    eq("digest score", card["score"], 82)
    eq("digest commits_365d", card["commits_365d"], 4)
    eq("digest ai_commits_365d", card["ai_commits_365d"], 2)
    eq("digest ai_share", card["ai_share"], 0.5)
    eq("digest week_commits", card["week_commits"], 2)
    eq("digest one_liner default", card["one_liner"], "")
    eq(
        "digest git flags",
        card["flags"],
        [
            ["unpushed", 2, now - 2000],
            ["uncommitted", 2, now - 600],
            ["unmerged", 2, now - 90000],
            ["worktrees", 1, now - 40000],
            ["stashes", 2, None],
            ["behind", 1, None],
        ],
    )

    # Non-git card
    plain_cid = store.codebase_id(str(tmp / "digest-plain"))
    plain_core = {
        "id": plain_cid,
        "root": str(tmp / "digest-plain"),
        "name": "digest-plain",
        "scanned_at": "2026-12-08 12:00",
        "scanned_ts": now,
        "is_git": False,
        "n_files": 2,
        "bytes": 100,
        "langs": {"Python": {"files": 1, "code": 5, "comment": 1, "blank": 0}},
        "src": {"files": 1, "lines": 5},
        "test": {"files": 0, "lines": 0},
        "todo_total": 0,
        "deps": [],
    }
    pctx = ScanContext(tmp / "digest-plain", plain_core, [], cid=plain_cid, now=now)
    pcard = digest.build(pctx, {})
    eq("digest plain week_commits", pcard["week_commits"], 0)
    eq("digest plain commits_365d", pcard["commits_365d"], 0)
    eq("digest plain ai_commits_365d", pcard["ai_commits_365d"], 0)
    eq("digest plain ai_share", pcard["ai_share"], None)
    eq("digest plain dirty", pcard["dirty"], 0)
    eq("digest plain has_remote", pcard["has_remote"], False)
    eq("digest plain commits_26w", pcard["commits_26w"], None)
    eq("digest plain flags", pcard["flags"], [["not_git", 1, None]])

    # view_flags (R32)
    eq("view_flags strips not_git when fresh", digest.view_flags(pcard, {"state": "idle"}, now + 3600), [])
    eq(
        "view_flags adds stale_scan at 10 days",
        digest.view_flags(pcard, {"state": "idle"}, now + 10 * 86400),
        [["stale_scan", 10, now]],
    )
    eq(
        "view_flags adds missing and scan_failed",
        digest.view_flags(
            {**pcard, "missing": True},
            {"state": "error", "since": now + 50},
            now + 10 * 86400,
        ),
        [["missing", 1, now], ["scan_failed", 1, now + 50]],
    )


def run(eq, tmp: Path) -> None:
    _run_context_tests(eq, tmp)
