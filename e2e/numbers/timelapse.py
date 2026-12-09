"""Known-numbers check for codestats.analyzers.timelapse (CONTRACTS 6.8, R5, R41, W15)."""
from __future__ import annotations

from pathlib import Path

from make_fixture import commit, js, new_repo, py, run_git, write


def _replay(frames: list[dict]) -> list[dict[str, int]]:
    """Reconstruct the full {path: lines} snapshot for each frame from set/del diffs."""
    state: dict[str, int] = {}
    snaps: list[dict[str, int]] = []
    for f in frames:
        for p in f.get("del", []):
            state.pop(p, None)
        for p, v in f.get("set", {}).items():
            state[p] = v
        snaps.append(dict(state))
    return snaps


def run(eq, tmp: Path) -> None:
    from codestats.analyzers import timelapse
    from codestats.context import ScanContext
    from codestats.gitlog import load_commits
    from codestats.scanner import scan

    eq("timelapse NAME", timelapse.NAME, "timelapse")
    eq("timelapse VERSION", timelapse.VERSION, 1)

    # ---- 1. Real 6-commit repository with growth, shrink, delete, renames, non-code, SKIP_DIRS
    repo = new_repo(tmp / "tl-repo")
    t0 = 1_700_000_000

    # c1: src/app.py = 10+2+1 = 13 lines; src/util.js = 5+5+2 = 12 lines;
    #     README.md (non-code) and node_modules/pkg/lib.js (SKIP_DIRS) ignored -> total 25
    write(repo / "src" / "app.py", py(10, ["one", "two"], 1))
    write(repo / "src" / "util.js", js(5, 2))
    write(repo / "README.md", "\n".join(f"doc {i}" for i in range(5)) + "\n")
    write(repo / "node_modules" / "pkg" / "lib.js", js(4, 0))
    commit(repo, "c1 init", when=t0)

    # c2: src/app.py grows to 20+2+1 = 23 (+10); src/old.py added = 6 lines -> total 41
    write(repo / "src" / "app.py", py(20, ["one", "two"], 1))
    write(repo / "src" / "old.py", py(6, [], 0))
    commit(repo, "c2 grow and add old", when=t0 + 3600)

    # c3: pure rename src/app.py -> src/core/app.py (23 lines); delete src/old.py -> total 35
    (repo / "src" / "core").mkdir(parents=True, exist_ok=True)
    run_git(repo, "mv", "src/app.py", "src/core/app.py")
    run_git(repo, "rm", "-q", "src/old.py")
    commit(repo, "c3 rename app and delete old", when=t0 + 7200)

    # c4: rename + edit src/util.js -> src/helpers.js (12+3 = 15); add src/temp.py (4) -> total 42
    run_git(repo, "mv", "src/util.js", "src/helpers.js")
    write(repo / "src" / "helpers.js", js(8, 2))
    write(repo / "src" / "temp.py", py(4, [], 0))
    commit(repo, "c4 rename+edit util and add temp", when=t0 + 10800)

    # c5: code -> non-code rename src/temp.py -> notes/temp.txt (dropped); README edit -> total 38
    (repo / "notes").mkdir(parents=True, exist_ok=True)
    run_git(repo, "mv", "src/temp.py", "notes/temp.txt")
    write(repo / "README.md", "\n".join(f"doc {i}" for i in range(8)) + "\n")
    commit(repo, "c5 rename code to txt and edit readme", when=t0 + 14400)

    # c6: shrink src/core/app.py to 15+2+1 = 18 (-5) -> total 33
    write(repo / "src" / "core" / "app.py", py(15, ["one", "two"], 1))
    commit(repo, "c6 shrink app", when=t0 + 18000)

    core = scan(repo)
    commits_data = load_commits(repo)
    commits = commits_data["commits"]
    ctx = ScanContext(repo, core, commits)
    res = timelapse.analyze(ctx)
    frames = res.get("frames", [])

    eq("timelapse 6-commit frame count", len(frames), 6)
    eq("timelapse 6-commit n values (1-based)", [f["n"] for f in frames], [1, 2, 3, 4, 5, 6])
    eq("timelapse 6-commit timestamps", [f["ts"] for f in frames], [t0 + 3600 * i for i in range(6)])
    eq("timelapse 6-commit hashes", [f["h"] for f in frames], [c["h"] for c in commits])
    eq("timelapse 6-commit totals", [f["total"] for f in frames], [25, 41, 35, 42, 38, 33])

    eq("timelapse c1 set", frames[0]["set"] if frames else None, {"src/app.py": 13, "src/util.js": 12})
    eq("timelapse c1 del", frames[0]["del"] if frames else None, [])
    eq("timelapse c2 set", frames[1]["set"] if len(frames) > 1 else None, {"src/app.py": 23, "src/old.py": 6})
    eq("timelapse c2 del", frames[1]["del"] if len(frames) > 1 else None, [])
    eq("timelapse c3 set", frames[2]["set"] if len(frames) > 2 else None, {"src/core/app.py": 23})
    eq("timelapse c3 del", frames[2]["del"] if len(frames) > 2 else None, ["src/app.py", "src/old.py"])
    eq("timelapse c4 set", frames[3]["set"] if len(frames) > 3 else None, {"src/helpers.js": 15, "src/temp.py": 4})
    eq("timelapse c4 del", frames[3]["del"] if len(frames) > 3 else None, ["src/util.js"])
    eq("timelapse c5 set", frames[4]["set"] if len(frames) > 4 else None, {})
    eq("timelapse c5 del", frames[4]["del"] if len(frames) > 4 else None, ["src/temp.py"])
    eq("timelapse c6 set", frames[5]["set"] if len(frames) > 5 else None, {"src/core/app.py": 18})
    eq("timelapse c6 del", frames[5]["del"] if len(frames) > 5 else None, [])

    replayed = _replay(frames)
    expected_snaps = [
        {"src/app.py": 13, "src/util.js": 12},
        {"src/app.py": 23, "src/old.py": 6, "src/util.js": 12},
        {"src/core/app.py": 23, "src/util.js": 12},
        {"src/core/app.py": 23, "src/helpers.js": 15, "src/temp.py": 4},
        {"src/core/app.py": 23, "src/helpers.js": 15},
        {"src/core/app.py": 18, "src/helpers.js": 15},
    ]
    eq("timelapse replay matches every frame", replayed, expected_snaps)
    eq("timelapse last frame matches core code_lines_total", frames[-1]["total"] if frames else None, core["code_lines_total"])

    # ---- 2. >120 commits sampling (W15-7: round(i * (N - 1) / 119)) and transient file omission
    n_big = 360
    big_commits = []
    for idx in range(n_big):
        files = [[1, 0, "a.py"]]
        if idx == 1:
            files.append([5, 0, "transient.py"])
        elif idx == 2:
            files.append([0, 5, "transient.py"])
        big_commits.append({
            "h": f"h{idx:03d}",
            "ts": t0 + idx * 60,
            "author": "Fixture",
            "helper": "",
            "ai": False,
            "subject": f"commit {idx + 1}",
            "files": files,
            "renames": [],
        })
    big_ctx = ScanContext(tmp / "synthetic-big", {"id": "syntheticbig", "files": []}, big_commits)
    big_res = timelapse.analyze(big_ctx)
    big_frames = big_res.get("frames", [])
    want_indices = [round(i * (n_big - 1) / 119) for i in range(120)]
    eq("timelapse >120 frame count", len(big_frames), 120)
    eq("timelapse >120 n values", [f["n"] for f in big_frames], [k + 1 for k in want_indices])
    eq("timelapse >120 totals", [f["total"] for f in big_frames], [k + 1 for k in want_indices])
    eq("timelapse >120 transient file absent from set", all("transient.py" not in f["set"] for f in big_frames), True)
    eq("timelapse >120 transient file absent from del", all("transient.py" not in f["del"] for f in big_frames), True)
    big_replayed = _replay(big_frames)
    eq("timelapse >120 final state", big_replayed[-1] if big_replayed else None, {"a.py": n_big})

    # ---- 3. Simultaneous swap rename in a single commit
    swap_commits = [
        {"h": "s1", "ts": t0, "author": "Fixture", "helper": "", "ai": False, "subject": "init",
         "files": [[10, 0, "a.py"], [20, 0, "b.py"]], "renames": []},
        {"h": "s2", "ts": t0 + 60, "author": "Fixture", "helper": "", "ai": False, "subject": "swap",
         "files": [[0, 0, "b.py"], [0, 0, "a.py"]], "renames": [["a.py", "b.py"], ["b.py", "a.py"]]},
    ]
    swap_ctx = ScanContext(tmp / "synthetic-swap", {"id": "syntheticswap", "files": []}, swap_commits)
    swap_frames = timelapse.analyze(swap_ctx).get("frames", [])
    eq("timelapse swap frame 2 total", swap_frames[1]["total"] if len(swap_frames) > 1 else None, 30)
    eq("timelapse swap replay final", _replay(swap_frames)[-1] if swap_frames else None, {"a.py": 20, "b.py": 10})

    # ---- 4. Boundary commit counts: N=1, N=120 (exact cap), N=121 (first sampled)
    def _synth(n: int) -> list[dict]:
        return [
            {"h": f"b{i}", "ts": t0 + i, "author": "Fixture", "helper": "", "ai": False,
             "subject": f"c{i + 1}", "files": [[1, 0, "m.py"]], "renames": []}
            for i in range(n)
        ]

    f1 = timelapse.analyze(ScanContext(tmp / "b1", {"id": "b1cid0000000", "files": []}, _synth(1)))["frames"]
    eq("timelapse N=1 frames", [(f["n"], f["total"], f["del"]) for f in f1], [(1, 1, [])])

    f120 = timelapse.analyze(ScanContext(tmp / "b120", {"id": "b120cid00000", "files": []}, _synth(120)))["frames"]
    eq("timelapse N=120 count", len(f120), 120)
    eq("timelapse N=120 n range", [f["n"] for f in f120], list(range(1, 121)))

    f121 = timelapse.analyze(ScanContext(tmp / "b121", {"id": "b121cid00000", "files": []}, _synth(121)))["frames"]
    eq("timelapse N=121 count", len(f121), 120)
    eq("timelapse N=121 first and last n", (f121[0]["n"], f121[-1]["n"]), (1, 121))
    eq("timelapse N=121 last total", f121[-1]["total"], 121)

    # ---- 5. Empty / non-git history
    plain = tmp / "plain"
    plain.mkdir()
    plain_commits = load_commits(plain)["commits"]
    empty_ctx = ScanContext(plain, {"id": "plaincid0000", "files": []}, plain_commits)
    eq("timelapse empty commits", timelapse.analyze(empty_ctx), {"frames": []})
