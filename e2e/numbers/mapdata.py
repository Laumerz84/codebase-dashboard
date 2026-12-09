"""Known-numbers check for codestats.filehist and codestats.mapdata (CONTRACTS 11, R8, R41).

Every expected value below is derived directly from the fixture declarations and the approved
rules in CONTRACTS 11, R8, R11, R41, and W21-10..W21-13.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path

from codestats import filehist, gitlog, mapdata, scanner, store
from make_fixture import commit, css, js, new_repo, py, run_git, write


def _envelope(data: dict) -> dict:
    return {"v": 1, "at": 1_700_000_000.0, "seconds": 0.01, "ok": True, "error": None, "data": data}


def _commit_as(root: Path, author: str, message: str, when: datetime) -> None:
    run_git(root, "config", "user.name", author)
    commit(root, message, when=when)


def run(eq, tmp: Path) -> None:
    saved_env = dict(os.environ)
    os.environ["CODESTATS_DATA"] = str(tmp / "data")
    try:
        # ---- 1. Unscanned / unknown cid (R41, W21-13)
        eq("mapdata unscanned", mapdata.build("000000000000"), {"files": [], "people": [], "scanned_ts": None})
        eq("filehist unscanned", filehist.file_history("000000000000", "src/app.py"), None)

        # ---- 2. Git repo fixture with declared commits, AI/human helpers, dirty file & untracked dir
        now = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
        t_dt = [now - timedelta(days=d) for d in (20, 10, 5, 3, 1)]
        t_ts = [int(dt.timestamp()) for dt in t_dt]

        repo = new_repo(tmp / "repo-git")
        # c1: Alice adds 4 code files + README.md
        # src/app.py: 10 code + 2 comments + 1 blank = 13 physical lines
        write(repo / "src" / "app.py", py(10, ["TODO: one", "plain"], 1))
        # src/util.js: 5 comments + 5 code + 0 blank = 10 physical lines
        write(repo / "src" / "util.js", js(5, 0))
        # src/ui/style.css: 2 comments + 1 blank + 5 code = 8 physical lines
        write(repo / "src" / "ui" / "style.css", css(5))
        # tests/test_app.py: 1 comment + 8 code + 1 blank = 10 physical lines
        write(repo / "tests" / "test_app.py", py(8, ["test"], 1))
        write(repo / "README.md", "# Demo\nline 1\nline 2\n")
        _commit_as(repo, "Alice", "c1 initial", t_dt[0])

        # c2: Alice + Claude Opus 5.5 (AI) grows app.py (+15/-0 -> 28 lines) and util.js (+5/-0 -> 15 lines)
        write(repo / "src" / "app.py", py(25, ["TODO: one", "plain"], 1))
        write(repo / "src" / "util.js", js(10, 0))
        _commit_as(
            repo,
            "Alice",
            "c2 grow app and util\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>",
            t_dt[1],
        )

        # c3: Alice + Claude Sonnet 4.6 (AI) trims app.py (+0/-5 -> 23 lines)
        write(repo / "src" / "app.py", py(20, ["TODO: one", "plain"], 1))
        _commit_as(
            repo,
            "Alice",
            "c3 trim app\n\nCo-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>",
            t_dt[2],
        )

        # c4: Bob + Pat (non-AI helper -> credits author Bob) edits util.js (+2/-0 -> 17 lines)
        write(repo / "src" / "util.js", js(12, 0))
        _commit_as(
            repo,
            "Bob",
            "c4 bob util\n\nCo-Authored-By: Pat <pat@example.invalid>",
            t_dt[3],
        )

        # c5: Alice + Gemini 2.5 (AI -> normalized "Gemini") adds src/extra.py (6 code lines)
        write(repo / "src" / "extra.py", py(6, [], 0))
        _commit_as(
            repo,
            "Alice",
            "c5 add extra\n\nCo-Authored-By: Gemini 2.5 <g@example.invalid>",
            t_dt[4],
        )

        # Uncommitted edits: modify src/app.py (22 code lines, 2 TODOs) and add untracked dir src/newdir/draft.py
        write(repo / "src" / "app.py", py(22, ["TODO: one", "FIXME: two"], 1))
        write(repo / "src" / "newdir" / "draft.py", py(3, [], 0))

        core = scanner.scan(repo.resolve())
        cid = core["id"]
        commits_doc = gitlog.load_commits(repo.resolve())
        store.save_json(cid, "core", core)
        store.save_json(cid, "commits", commits_doc)

        # Seed contract-shaped analyzer outputs (independent of parallel Phase 3 workers)
        store.save_json(
            cid,
            "perfile-tangle",
            {
                "v": 1,
                "files": {
                    # Deliberately unsorted to verify deterministic sort (-score, -length, line, name)
                    "src/app.py": [0, 0, [["helper", 5, 10, 3, True], ["main", 20, 30, 8, True]]],
                    # Present in perfile-tangle but omitted from tangle.json["functions"] (tests R8)
                    "src/extra.py": [0, 0, [["low_fn", 1, 5, 1, True]]],
                },
            },
        )
        store.save_json(
            cid,
            "tangle",
            _envelope(
                {
                    "functions": [["src/app.py", "main", 20, 30, 8, True]],
                    "files": {
                        "src/app.py": [2, 30, 8, 11],
                        "src/extra.py": [1, 5, 1, 1],
                    },
                    "totals": {"functions": 3, "over_50_lines": 0, "over_10_score": 0},
                }
            ),
        )
        store.save_json(
            cid,
            "coupling",
            _envelope(
                {
                    "pairs": [["src/app.py", "src/util.js", 3, 0.75]],
                    "by_file": {"src/app.py": [["src/util.js", 3, 0.75]]},
                }
            ),
        )
        store.save_json(
            cid,
            "duplicates",
            _envelope({"blocks": [], "by_file": {"src/app.py": 12}, "dup_lines": 12}),
        )
        store.save_json(
            cid,
            "imports",
            _envelope(
                {
                    "nodes": [],
                    "edges": [
                        ["src/app.py", "src/extra.py"],
                        ["tests/test_app.py", "src/app.py"],
                        ["src/util.js", "src/app.py"],
                    ],
                    "cycles": [],
                    "external": [],
                    "unresolved": 0,
                }
            ),
        )
        store.save_json(
            cid,
            "untested",
            _envelope(
                {
                    "untested_hot": [],
                    "tested": 1,
                    "untested": 4,
                    "by_file": {"src/app.py": ["tests/test_app.py"]},
                }
            ),
        )

        # ---- Check mapdata.build(cid)
        md = mapdata.build(cid)
        eq("mapdata keys", sorted(md.keys()), ["files", "people", "scanned_ts"])
        eq("mapdata scanned_ts", md["scanned_ts"], core["scanned_ts"])
        # File counts: Alice=3 (style.css, util.js, test_app.py), Claude=1 (app.py), Gemini=1 (extra.py)
        eq("mapdata people", md["people"], [["Alice", False], ["Claude", True], ["Gemini", True]])

        by_path = {row[0]: row for row in md["files"]}
        eq(
            "mapdata file order",
            [row[0] for row in md["files"]],
            [
                "src/app.py",
                "src/extra.py",
                "src/newdir/draft.py",
                "src/ui/style.css",
                "src/util.js",
                "tests/test_app.py",
            ],
        )
        # Row format (11 elems): [path, lang, lines, changes_90d, last_ts, max_score, who, dirty, todos, dup_lines, top_fn]
        eq(
            "mapdata src/app.py",
            by_path.get("src/app.py"),
            ["src/app.py", "Python", 22, 3, t_ts[2], 8, "Claude", 1, 2, 12, "main"],
        )
        eq(
            "mapdata src/extra.py (perfile top_fn)",
            by_path.get("src/extra.py"),
            ["src/extra.py", "Python", 6, 1, t_ts[4], 1, "Gemini", 0, 0, 0, "low_fn"],
        )
        eq(
            "mapdata src/util.js (tie-break Alice)",
            by_path.get("src/util.js"),
            ["src/util.js", "JavaScript", 12, 3, t_ts[3], 0, "Alice", 0, 0, 0, ""],
        )
        eq(
            "mapdata src/newdir/draft.py (untracked dir dirty, 0 commits)",
            by_path.get("src/newdir/draft.py"),
            ["src/newdir/draft.py", "Python", 3, 0, None, 0, "", 1, 0, 0, ""],
        )

        # ---- Check filehist.file_history(cid, path)
        fh = filehist.file_history(cid, "src/app.py")
        eq(
            "filehist keys",
            sorted(fh.keys()) if isinstance(fh, dict) else None,
            [
                "commits",
                "dup_lines",
                "functions",
                "imported_by",
                "imports",
                "language",
                "lines",
                "path",
                "size_series",
                "tests",
                "together",
            ],
        )
        eq("filehist app path", fh["path"], "src/app.py")
        eq("filehist app language", fh["language"], "Python")
        eq("filehist app lines (code)", fh["lines"], 22)
        eq("filehist app size_series", fh["size_series"], [[t_ts[0], 13], [t_ts[1], 28], [t_ts[2], 23]])
        # commits newest first: [c3, c2, c1], checking all fields except hash value (assert hash is non-empty str)
        eq(
            "filehist app commits shape",
            [c[1:] for c in fh["commits"]],
            [
                [t_ts[2], "Alice", "Claude Sonnet 4.6", True, "c3 trim app", 0, 5],
                [t_ts[1], "Alice", "Claude Opus 5.5", True, "c2 grow app and util", 15, 0],
                [t_ts[0], "Alice", "", False, "c1 initial", 13, 0],
            ],
        )
        eq("filehist app commit hashes non-empty", all(isinstance(c[0], str) and len(c[0]) > 0 for c in fh["commits"]), True)
        eq(
            "filehist app functions (6-elem sorted)",
            fh["functions"],
            [
                ["src/app.py", "main", 20, 30, 8, True],
                ["src/app.py", "helper", 5, 10, 3, True],
            ],
        )
        eq("filehist app together", fh["together"], [["src/util.js", 3, 0.75]])
        eq("filehist app dup_lines", fh["dup_lines"], 12)
        eq("filehist app tests (R41)", fh["tests"], ["tests/test_app.py"])
        eq("filehist app imports", fh["imports"], ["src/extra.py"])
        eq("filehist app imported_by", fh["imported_by"], ["src/util.js", "tests/test_app.py"])

        # R8: file whose function is only in perfile-tangle.json, not in tangle.json["functions"]
        fh_extra = filehist.file_history(cid, "src/extra.py")
        eq("filehist extra functions from perfile-tangle", fh_extra["functions"], [["src/extra.py", "low_fn", 1, 5, 1, True]])

        # Path normalization & unknown / non-code paths
        eq("filehist backslash normalization", filehist.file_history(cid, "src\\app.py"), fh)
        eq("filehist dot-slash normalization", filehist.file_history(cid, "./src/app.py"), fh)
        eq("filehist non-code file -> None", filehist.file_history(cid, "README.md"), None)
        eq("filehist unknown path -> None", filehist.file_history(cid, "src/missing.py"), None)

        # ---- 3. Non-git folder with no commits.json and no analyzer files
        plain = tmp / "repo-plain"
        write(plain / "main.py", py(5, ["c"], 1))
        plain_core = scanner.scan(plain.resolve())
        plain_cid = plain_core["id"]
        store.save_json(plain_cid, "core", plain_core)

        eq(
            "mapdata plain no analyzers",
            mapdata.build(plain_cid),
            {
                "files": [["main.py", "Python", 5, 0, None, 0, "", 0, 0, 0, ""]],
                "people": [],
                "scanned_ts": plain_core["scanned_ts"],
            },
        )
        eq(
            "filehist plain no analyzers",
            filehist.file_history(plain_cid, "main.py"),
            {
                "path": "main.py",
                "language": "Python",
                "lines": 5,
                "commits": [],
                "size_series": [],
                "functions": [],
                "together": [],
                "dup_lines": 0,
                "tests": [],
                "imported_by": [],
                "imports": [],
            },
        )

        # ---- 4. 50-commit cap on file_history["commits"], uncapped size_series
        cap_cid = "cafecafecafe"
        store.save_json(
            cap_cid,
            "core",
            {
                "schema": 2,
                "id": cap_cid,
                "scanned_ts": 1_700_000_999.0,
                "is_git": True,
                "files": [["a.py", "Python", 60, 0, 0, 600, 60, 0]],
            },
        )
        synthetic_commits = [
            {
                "h": f"h{i:03d}",
                "ts": 1_700_000_000 + i * 60,
                "author": "Alice",
                "helper": "",
                "ai": False,
                "subject": f"commit {i}",
                "files": [[1, 0, "a.py"]],
                "renames": [],
            }
            for i in range(1, 61)
        ]
        store.save_json(cap_cid, "commits", {"v": 1, "head": "deadbeef", "commits": synthetic_commits})
        fh_cap = filehist.file_history(cap_cid, "a.py")
        eq("filehist commits capped at 50", len(fh_cap["commits"]), 50)
        eq("filehist commits newest first (h060)", fh_cap["commits"][0][0], "h060")
        eq("filehist commits oldest kept (h011)", fh_cap["commits"][-1][0], "h011")
        eq("filehist size_series uncapped (60)", len(fh_cap["size_series"]), 60)
        eq("filehist size_series first", fh_cap["size_series"][0], [1_700_000_060, 1])
        eq("filehist size_series last", fh_cap["size_series"][-1], [1_700_003_600, 60])
    finally:
        for k in list(os.environ.keys()):
            if k not in saved_env:
                del os.environ[k]
        os.environ.update(saved_env)
