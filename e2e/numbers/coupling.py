"""Known-numbers check for codestats.analyzers.coupling (CONTRACTS 6.3, R0b, R8, R42-R51)."""
from __future__ import annotations

from pathlib import Path

from make_fixture import commit, new_repo, py, run_git, write


def _make_commit(ts: int, paths: list[str], idx: int = 0) -> dict:
    return {
        "h": f"{idx:07x}",
        "ts": ts,
        "author": "Fixture",
        "helper": "",
        "ai": False,
        "subject": f"c{idx}",
        "files": [[1, 0, p] for p in paths],
        "renames": [],
    }


def _make_core(paths: list[str]) -> dict:
    return {
        "id": "couplingtest",
        "files": [[p, "Python", 10, 0, 0, 100, 1, 0] for p in sorted(paths)],
    }


def run(eq, tmp: Path) -> None:
    from codestats.analyzers import coupling
    from codestats.context import ScanContext
    from codestats.gitlog import load_commits
    from codestats.scanner import scan

    eq("coupling NAME", coupling.NAME, "coupling")
    eq("coupling VERSION", coupling.VERSION, 1)

    # ---- 1. End-to-end real git fixture (scanner + gitlog + ScanContext + coupling)
    repo = new_repo(tmp / "repo")
    now = 1_750_000_000
    day = 86400

    # c1: 400 days old (> 365 days -> excluded from window)
    for name in ("a.py", "b.py", "c.py", "d.py", "e.py", "solo1.py", "solo2.py", "deleted.py"):
        write(repo / name, py(5, [], 0))
    write(repo / "README.md", "initial\n")
    commit(repo, "c1 old init", when=now - 400 * day)

    # c2..c4: (a.py, b.py) + non-code README.md (3 times)
    for i in range(3):
        write(repo / "a.py", py(6 + i, [], 0))
        write(repo / "b.py", py(6 + i, [], 0))
        write(repo / "README.md", f"rev {i}\n")
        commit(repo, f"ab {i}", when=now - (30 - i) * day)

    # c5: (a.py, b.py, c.py) (1 time)
    write(repo / "a.py", py(10, [], 0))
    write(repo / "b.py", py(10, [], 0))
    write(repo / "c.py", py(10, [], 0))
    commit(repo, "abc", when=now - 27 * day)

    # c6..c7: (b.py, c.py) (2 times)
    for i in range(2):
        write(repo / "b.py", py(11 + i, [], 0))
        write(repo / "c.py", py(11 + i, [], 0))
        commit(repo, f"bc {i}", when=now - (26 - i) * day)

    # c8: solo edit to a.py (counts in n(a.py) per R42-R51 -> n(a)=5, n(b)=6 -> 4/5 = 0.8)
    write(repo / "a.py", py(15, [], 0))
    commit(repo, "a solo", when=now - 24 * day)

    # c9..c11: (solo1.py, solo2.py) together 3 times
    for i in range(3):
        write(repo / "solo1.py", py(6 + i, [], 0))
        write(repo / "solo2.py", py(6 + i, [], 0))
        commit(repo, f"s12 together {i}", when=now - (23 - i) * day)

    # c12..c15: 4 solo edits to solo1.py; c16..c19: 4 solo edits to solo2.py
    # n(solo1)=7, n(solo2)=7, together=3 -> strength = 3/7 < 0.5 (excluded because 1-file commits count in n(x))
    for i in range(4):
        write(repo / "solo1.py", py(10 + i, [], 0))
        commit(repo, f"s1 solo {i}", when=now - (20 - i) * day)
    for i in range(4):
        write(repo / "solo2.py", py(10 + i, [], 0))
        commit(repo, f"s2 solo {i}", when=now - (16 - i) * day)

    # c20..c21: (d.py, e.py) together 2 times (< 3 -> excluded)
    for i in range(2):
        write(repo / "d.py", py(6 + i, [], 0))
        write(repo / "e.py", py(6 + i, [], 0))
        commit(repo, f"de {i}", when=now - (12 - i) * day)

    # c22..c24: (c.py, deleted.py) 3 times, then c25 deletes deleted.py
    # deleted.py is not a current file, so c22..c24 touch only {c.py} (1 current file -> adds 3 to n(c.py)).
    # n(c.py) = 3 (c5,c6,c7) + 3 (c22..c24) = 6; together(b, c) = 3; strength = 3 / min(6, 6) = 0.5 (exact boundary!)
    for i in range(3):
        write(repo / "c.py", py(15 + i, [], 0))
        write(repo / "deleted.py", py(6 + i, [], 0))
        commit(repo, f"c del {i}", when=now - (10 - i) * day)
    run_git(repo, "rm", "-q", "deleted.py")
    commit(repo, "remove deleted.py", when=now - 7 * day)

    core = scan(repo)
    commits = load_commits(repo)["commits"]
    ctx = ScanContext(repo, core, commits, now=now)
    res = coupling.analyze(ctx)

    eq("coupling git pairs", res["pairs"], [
        ["a.py", "b.py", 4, 0.8],
        ["b.py", "c.py", 3, 0.5],
    ])
    eq("coupling git by_file", res["by_file"], {
        "a.py": [["b.py", 4, 0.8]],
        "b.py": [["a.py", 4, 0.8], ["c.py", 3, 0.5]],
        "c.py": [["b.py", 3, 0.5]],
    })

    # ---- 2. Bulk commits (> 30 current files) skipped for both n(x) and together; == 30 included;
    #         pairs capped at 100 while by_file uses all qualifying pairs and caps at 5 per file
    files31 = [f"f{i:02d}.py" for i in range(31)]
    bulk31_commits = [_make_commit(now - (10 - i) * day, files31, i) for i in range(4)]
    ctx31 = ScanContext(tmp, _make_core(files31), bulk31_commits, now=now)
    res31 = coupling.analyze(ctx31)
    eq("coupling >30 files skipped", res31, {"pairs": [], "by_file": {}})

    # Verify >30 bulk commits also do not inflate n(x) for real pairs
    mixed_commits = bulk31_commits + [
        _make_commit(now - (5 - i) * day, ["f00.py", "f01.py"], 10 + i) for i in range(3)
    ]
    ctx_mixed = ScanContext(tmp, _make_core(files31), mixed_commits, now=now)
    res_mixed = coupling.analyze(ctx_mixed)
    eq("coupling >30 excluded from n(x)", res_mixed["pairs"], [["f00.py", "f01.py", 3, 1.0]])

    # Exactly 30 files changed together 3 times -> 435 qualifying pairs -> pairs capped at 100,
    # every file (even f29.py, outside top-100 pairs) gets its top 5 partners in by_file
    files30 = [f"f{i:02d}.py" for i in range(30)]
    commits30 = [_make_commit(now - (3 - i) * day, files30, i) for i in range(3)]
    ctx30 = ScanContext(tmp, _make_core(files30), commits30, now=now)
    res30 = coupling.analyze(ctx30)
    eq("coupling pairs capped at 100", len(res30["pairs"]), 100)
    eq("coupling pairs first", res30["pairs"][0] if res30["pairs"] else None, ["f00.py", "f01.py", 3, 1.0])
    eq("coupling by_file has all 30 files", len(res30["by_file"]), 30)
    eq("coupling by_file f29 capped at 5", res30["by_file"].get("f29.py"), [
        ["f00.py", 3, 1.0],
        ["f01.py", 3, 1.0],
        ["f02.py", 3, 1.0],
        ["f03.py", 3, 1.0],
        ["f04.py", 3, 1.0],
    ])

    # ---- 3. Newest-3,000 cap runs before skipping <2/>30 commits
    cap_files = ["old_a.py", "old_b.py", "new_a.py", "new_b.py", "other.py"]
    cap_commits = (
        [_make_commit(now - 200 * day + i, ["old_a.py", "old_b.py"], i) for i in range(5)]
        + [_make_commit(now - 100 * day + i, ["other.py"], 10 + i) for i in range(2997)]
        + [_make_commit(now - 10 * day + i, ["new_a.py", "new_b.py"], 4000 + i) for i in range(3)]
    )
    ctx_cap = ScanContext(tmp, _make_core(cap_files), cap_commits, now=now)
    res_cap = coupling.analyze(ctx_cap)
    eq("coupling newest 3000 cap", res_cap["pairs"], [["new_a.py", "new_b.py", 3, 1.0]])

    # ---- 4. Exact >= 0.5 threshold (100/201=0.4975 excluded), exact sort tie-break,
    #         365-day exact boundary, duplicate path in one commit, empty/non-git
    exact_files = ["p.py", "q.py", "a1.py", "a2.py", "z1.py", "z2.py", "dup_a.py", "dup_b.py", "b1.py", "b2.py"]
    exact_commits: list[dict] = []
    idx = 0
    # p.py & q.py: together 100, each +101 solo -> 100/201 = 0.4975 (rounds to 0.50, must NOT qualify)
    for _ in range(100):
        exact_commits.append(_make_commit(now - 10 * day, ["p.py", "q.py"], idx)); idx += 1
    for _ in range(101):
        exact_commits.append(_make_commit(now - 9 * day, ["p.py"], idx)); idx += 1
        exact_commits.append(_make_commit(now - 9 * day, ["q.py"], idx)); idx += 1
    # z1/z2: together 100, n=149 -> 0.6711... (rounds to 0.67)
    # a1/a2: together 100, n=150 -> 0.6666... (rounds to 0.67)
    # Exact strength puts z1/z2 ahead of a1/a2 despite both rounding to 0.67
    for _ in range(100):
        exact_commits.append(_make_commit(now - 8 * day, ["z1.py", "z2.py"], idx)); idx += 1
        exact_commits.append(_make_commit(now - 8 * day, ["a1.py", "a2.py"], idx)); idx += 1
    for _ in range(49):
        exact_commits.append(_make_commit(now - 7 * day, ["z1.py"], idx)); idx += 1
        exact_commits.append(_make_commit(now - 7 * day, ["z2.py"], idx)); idx += 1
    for _ in range(50):
        exact_commits.append(_make_commit(now - 7 * day, ["a1.py"], idx)); idx += 1
        exact_commits.append(_make_commit(now - 7 * day, ["a2.py"], idx)); idx += 1
    # Duplicate paths in a single commit: 2 commits listing dup_a twice + dup_b once -> together = 2 (< 3)
    for _ in range(2):
        exact_commits.append(_make_commit(now - 6 * day, ["dup_a.py", "dup_a.py", "dup_b.py"], idx)); idx += 1
    # 365-day exact boundary: 1 commit at now - 365*86400 - 1 (excluded), 3 at now - 365*86400 (included)
    exact_commits.append(_make_commit(now - 365 * day - 1, ["b1.py", "b2.py"], idx)); idx += 1
    for _ in range(3):
        exact_commits.append(_make_commit(now - 365 * day, ["b1.py", "b2.py"], idx)); idx += 1

    ctx_exact = ScanContext(tmp, _make_core(exact_files), exact_commits, now=now)
    res_exact = coupling.analyze(ctx_exact)
    eq("coupling exact threshold & sort & boundary & dedup", res_exact["pairs"], [
        ["z1.py", "z2.py", 100, 0.67],
        ["a1.py", "a2.py", 100, 0.67],
        ["b1.py", "b2.py", 3, 1.0],
    ])

    # ---- 5. Empty commits / empty files
    eq("coupling empty commits", coupling.analyze(ScanContext(tmp, _make_core(["a.py"]), [], now=now)), {
        "pairs": [],
        "by_file": {},
    })
    eq("coupling empty files", coupling.analyze(ScanContext(tmp, _make_core([]), commits30, now=now)), {
        "pairs": [],
        "by_file": {},
    })
