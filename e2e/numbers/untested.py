"""Known-numbers check for the untested analyzer (CONTRACTS 6.7, R8, R41, W14)."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from codestats.analyzers import untested
from codestats.context import ScanContext
from codestats.scanner import scan
from make_fixture import build, commit, css, js, new_repo, py, write


def _run_case_git(eq, tmp: Path) -> None:
    now = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
    repo = new_repo(tmp / "repo-git")

    # Commit 1 (10d ago): all source and test files.
    write(repo / "src" / "__init__.py", "")
    write(repo / "src" / "alpha.py", py(20, [], 0))
    write(repo / "src" / "Beta.py", py(15, [], 0))
    write(repo / "src" / "gamma.js", js(12, 0))
    write(repo / "src" / "delta.js", js(10, 0))
    write(repo / "src" / "epsilon.py", py(25, [], 0))
    write(repo / "src" / "app.py", py(10, [], 0))
    write(repo / "src" / "hot_small.py", py(6, [], 0))
    write(repo / "src" / "big_cold.py", py(50, [], 0))
    write(repo / "src" / "ui" / "style.css", css(8))
    write(repo / "tests" / "test_alpha.py", py(10, [], 0))
    write(repo / "tests" / "beta_test.py", py(10, [], 0))
    write(repo / "src" / "gamma.test.js", js(10, 0))
    write(repo / "src" / "DELTA.spec.js", js(10, 0))
    write(repo / "tests" / "test_app_extra.py", py(195, [], 0))
    write(repo / "tests" / "test_integration.py", py(10, [], 0))
    commit(repo, "c1 init", when=now - timedelta(days=10))

    # Commit 2 (5d ago)
    write(repo / "src" / "app.py", py(20, [], 0))
    write(repo / "src" / "hot_small.py", py(7, [], 0))
    write(repo / "src" / "epsilon.py", py(30, [], 0))
    write(repo / "tests" / "test_app_extra.py", py(196, [], 0))
    commit(repo, "c2", when=now - timedelta(days=5))

    # Commit 3 (4d ago)
    write(repo / "src" / "app.py", py(30, [], 0))
    write(repo / "src" / "hot_small.py", py(8, [], 0))
    write(repo / "tests" / "test_app_extra.py", py(197, [], 0))
    commit(repo, "c3", when=now - timedelta(days=4))

    # Commit 4 (3d ago)
    write(repo / "src" / "app.py", py(40, [], 0))
    write(repo / "src" / "hot_small.py", py(9, [], 0))
    write(repo / "tests" / "test_app_extra.py", py(198, [], 0))
    commit(repo, "c4", when=now - timedelta(days=3))

    # Commit 5 (2d ago)
    write(repo / "src" / "hot_small.py", py(10, [], 0))
    write(repo / "tests" / "test_app_extra.py", py(199, [], 0))
    commit(repo, "c5", when=now - timedelta(days=2))

    # Commit 6 (1d ago): test file only, pushing it above all source files in lines and churn.
    write(repo / "tests" / "test_app_extra.py", py(200, [], 0))
    commit(repo, "c6", when=now - timedelta(days=1))

    core = scan(repo.resolve())
    imports_result = {
        "nodes": [],
        "edges": [
            ["tests/test_integration.py", "src/epsilon.py"],  # direct test -> src
            ["tests/test_integration.py", "src/alpha.py"],    # extra test for alpha
            ["src/epsilon.py", "src/app.py"],                 # transitive (non-test -> src), ignored
            ["src/alpha.py", "src/app.py"],                   # non-test -> src, ignored
        ],
        "cycles": [],
        "external": [],
        "unresolved": 0,
    }
    ctx = ScanContext(repo.resolve(), core, [], results={"imports": imports_result})
    res = untested.analyze(ctx)

    # Non-test max_changes=5 (hot_small.py), max_lines=50 (big_cold.py):
    #   src/app.py:       0.6*(4/5) + 0.4*(40/50) = 0.80
    #   src/hot_small.py: 0.6*(5/5) + 0.4*(10/50) = 0.68
    #   src/big_cold.py:  0.6*(1/5) + 0.4*(50/50) = 0.52
    #   src/ui/style.css: 0.6*(1/5) + 0.4*(8/50)  = 0.184
    #   src/__init__.py:  0 lines -> excluded from untested_hot, counted in untested.
    eq("untested git tested", res["tested"], 5)
    eq("untested git untested", res["untested"], 5)
    eq(
        "untested git untested_hot",
        res["untested_hot"],
        [
            ["src/app.py", 40, 4],
            ["src/hot_small.py", 10, 5],
            ["src/big_cold.py", 50, 1],
            ["src/ui/style.css", 8, 1],
        ],
    )
    eq(
        "untested git by_file",
        res["by_file"],
        {
            "src/Beta.py": ["tests/beta_test.py"],
            "src/alpha.py": ["tests/test_alpha.py", "tests/test_integration.py"],
            "src/delta.js": ["src/DELTA.spec.js"],
            "src/epsilon.py": ["tests/test_integration.py"],
            "src/gamma.js": ["src/gamma.test.js"],
        },
    )

    # Without imports result (None): falls back to name-matching only.
    ctx_no_imp = ScanContext(repo.resolve(), core, [], results=None)
    res_no_imp = untested.analyze(ctx_no_imp)
    eq("untested no-imports tested", res_no_imp["tested"], 4)
    eq("untested no-imports untested", res_no_imp["untested"], 6)
    eq(
        "untested no-imports untested_hot",
        res_no_imp["untested_hot"],
        [
            ["src/app.py", 40, 4],
            ["src/hot_small.py", 10, 5],
            ["src/big_cold.py", 50, 1],
            ["src/epsilon.py", 30, 2],
            ["src/ui/style.css", 8, 1],
        ],
    )
    eq("untested no-imports alpha tests", res_no_imp["by_file"].get("src/alpha.py"), ["tests/test_alpha.py"])
    eq("untested no-imports epsilon absent", "src/epsilon.py" in res_no_imp["by_file"], False)


def _run_case_plain_and_old(eq, tmp: Path) -> None:
    # Non-git folder: lines-only scoring, deterministic tie-breaking by path, 0-line excluded.
    plain = tmp / "repo-plain"
    write(plain / "a.py", py(20, [], 0))
    write(plain / "b.py", py(20, [], 0))
    write(plain / "c.py", py(30, [], 0))
    write(plain / "d.py", py(40, [], 0))
    write(plain / "test_d.py", py(10, [], 0))
    write(plain / "empty.py", "")
    core_p = scan(plain.resolve())
    res_p = untested.analyze(ScanContext(plain.resolve(), core_p, []))
    eq("untested plain tested", res_p["tested"], 1)
    eq("untested plain untested", res_p["untested"], 4)
    eq("untested plain by_file", res_p["by_file"], {"d.py": ["test_d.py"]})
    eq(
        "untested plain untested_hot",
        res_p["untested_hot"],
        [["c.py", 30, 0], ["a.py", 20, 0], ["b.py", 20, 0]],
    )

    # Git repo with all commits > 90 days ago (all changes_90d == 0 -> lines-only fallback).
    old = new_repo(tmp / "repo-old")
    write(old / "small.py", py(10, [], 0))
    write(old / "large.py", py(30, [], 0))
    commit(old, "ancient", when=datetime.now() - timedelta(days=200))
    core_o = scan(old.resolve())
    res_o = untested.analyze(ScanContext(old.resolve(), core_o, []))
    eq("untested old-git tested", res_o["tested"], 0)
    eq("untested old-git untested", res_o["untested"], 2)
    eq("untested old-git untested_hot", res_o["untested_hot"], [["large.py", 30, 0], ["small.py", 10, 0]])


def _run_case_caps_and_fx(eq, tmp: Path) -> None:
    # Top-50 hotspot cut: 45 tested (100 lines each) + 10 untested (50..41 lines) -> only top 5 untested in top 50.
    top50 = tmp / "repo-top50"
    for i in range(1, 46):
        write(top50 / f"t{i:02d}.py", py(100, [], 0))
        write(top50 / "tests" / f"test_t{i:02d}.py", py(5, [], 0))
    for i in range(1, 11):
        write(top50 / f"u{i:02d}.py", py(51 - i, [], 0))
    core_50 = scan(top50.resolve())
    res_50 = untested.analyze(ScanContext(top50.resolve(), core_50, []))
    eq("untested top50 tested", res_50["tested"], 45)
    eq("untested top50 untested", res_50["untested"], 10)
    eq(
        "untested top50 cut keeps 5",
        res_50["untested_hot"],
        [[f"u{i:02d}.py", 51 - i, 0] for i in range(1, 6)],
    )

    # Top-20 cap: 25 untested files all within top 50 -> capped at 20.
    cap20 = tmp / "repo-cap20"
    for i in range(1, 26):
        write(cap20 / f"m{i:02d}.py", py(31 - i, [], 0))
    core_20 = scan(cap20.resolve())
    res_20 = untested.analyze(ScanContext(cap20.resolve(), core_20, []))
    eq("untested cap20 untested", res_20["untested"], 25)
    eq("untested cap20 len", len(res_20["untested_hot"]), 20)
    eq("untested cap20 first", res_20["untested_hot"][0] if res_20["untested_hot"] else None, ["m01.py", 30, 0])
    eq("untested cap20 last", res_20["untested_hot"][-1] if res_20["untested_hot"] else None, ["m20.py", 11, 0])

    # Empty folder: no ZeroDivisionError.
    empty = tmp / "repo-empty"
    empty.mkdir(parents=True, exist_ok=True)
    core_e = scan(empty.resolve())
    res_e = untested.analyze(ScanContext(empty.resolve(), core_e, []))
    eq("untested empty", res_e, {"untested_hot": [], "tested": 0, "untested": 0, "by_file": {}})

    # Shared fx-git fixture.
    fx_root = tmp / "fx-suite"
    build(fx_root)
    fx_git = (fx_root / "fx-git").resolve()
    res_fx = untested.analyze(ScanContext(fx_git, scan(fx_git), []))
    eq("untested fx-git tested", res_fx["tested"], 1)
    eq("untested fx-git untested", res_fx["untested"], 2)
    eq("untested fx-git by_file", res_fx["by_file"], {"src/app.py": ["tests/test_app.py"]})
    eq(
        "untested fx-git untested_hot",
        res_fx["untested_hot"],
        [["src/util.js", 20, 3], ["src/ui/style.css", 12, 1]],
    )


def run(eq, tmp: Path) -> None:
    _run_case_git(eq, tmp)
    _run_case_plain_and_old(eq, tmp)
    _run_case_caps_and_fx(eq, tmp)
