"""Known-numbers checks for codestats.analyzers.health (v3 rubric & grade drivers)."""
from __future__ import annotations

from pathlib import Path

from codestats.analyzers import health
from codestats.context import ScanContext
from codestats.scanner import scan
from make_fixture import build

LABELS = [
    "Tests",
    "Tangle",
    "Duplicated code",
    "Busy files without tests",
    "Possible secrets",
    "Import loops",
    "Loose ends",
]


def run(eq, tmp: Path) -> None:
    eq("health NAME", health.NAME, "health")
    eq("health VERSION", health.VERSION, 3)

    # ---- Set 1: all-missing inputs -> score 100, grade A, all parts 0 "not measured"
    r1 = health.score({})
    eq("health all-missing score", r1["score"], 100)
    eq("health all-missing grade", r1["grade"], "A")
    eq("health all-missing labels", [p[0] for p in r1["parts"]], LABELS)
    eq("health all-missing penalties", [p[1] for p in r1["parts"]], [0.0] * 7)
    eq("health all-missing details", [p[2] for p in r1["parts"]], ["not measured"] * 7)
    eq("health all-missing drivers", health.drivers_summary(r1), "No deductions")

    # ---- Set 2: untested repo caps at 82 (B) even when everything else is clean
    r_untested = health.score({"test_ratio": 0.0, "is_git": True, "dirty": 0, "ahead": 0, "has_remote": True})
    eq("health untested max score 82", r_untested["score"], 82)
    eq("health untested max grade B", r_untested["grade"], "B")

    # ---- Set 3: mixed active codebase -> lands in B/C
    # Tests: (0.30 - 0.15) * 60 = 9.0
    # Tangle: 15% over 10 -> (15 - 5) * 0.40 = 4.0
    # Duplicated code: 40 / 1000 * 100 = 4.0% -> 4.0 * 0.75 = 3.0
    # Busy files without tests: 6 * 0.5 = 3.0
    # Possible secrets: 0 * 10 = 0.0
    # Import loops: 2 * 1.5 = 3.0
    # Loose ends: dirty=3 -> 2.0
    # Total penalty = 24.0 -> 100 - 24.0 = 76 -> grade B
    r2 = health.score({
        "test_ratio": 0.15,
        "tangle_functions": 100,
        "tangle_over_10": 15,
        "dup_lines": 40,
        "loc": 1000,
        "untested_hot": 6,
        "secrets": 0,
        "cycles": 2,
        "is_git": True,
        "dirty": 3,
        "ahead": 0,
        "has_remote": True,
    })
    eq("health mixed score", r2["score"], 76)
    eq("health mixed grade", r2["grade"], "B")
    eq("health mixed labels", [p[0] for p in r2["parts"]], LABELS)
    eq("health mixed penalties", [p[1] for p in r2["parts"]], [9.0, 4.0, 3.0, 3.0, 0.0, 3.0, 2.0])
    eq("health mixed drivers", health.drivers_summary(r2, limit=2), "-9 low tests, -4 tangled funcs")

    # ---- Set 4: all parts at or above cap -> penalties sum to 100 -> score 0, grade F
    # Caps: Tests 18, Tangle 18, Dup 18, Untested 8, Secrets 20, Cycles 8, Loose 10
    r3 = health.score({
        "test_ratio": 0.0,
        "tangle_functions": 10,
        "tangle_over_10": 8,
        "dup_lines": 500,
        "loc": 1000,
        "untested_hot": 20,
        "secrets": 3,
        "cycles": 8,
        "is_git": True,
        "dirty": 15,
        "ahead": 15,
        "has_remote": False,
    })
    eq("health capped score", r3["score"], 0)
    eq("health capped grade", r3["grade"], "F")
    eq("health capped penalties", [p[1] for p in r3["parts"]], [18.0, 18.0, 18.0, 8.0, 20.0, 8.0, 10.0])

    # ---- Zero-denominator and non-git edge cases
    r_edge = health.score({
        "test_ratio": 0.35,
        "tangle_functions": 0,
        "tangle_over_10": 0,
        "dup_lines": 0,
        "loc": 0,
        "is_git": False,
    })
    eq("health edge score (non-git only)", r_edge["score"], 91)
    eq("health edge grade", r_edge["grade"], "A")
    eq("health edge tests >= 0.30 penalty", r_edge["parts"][0][1], 0.0)
    eq("health edge tangle 0 funcs", (r_edge["parts"][1][1], r_edge["parts"][1][2]), (0.0, "0 functions parsed"))
    eq("health edge dup loc==0", (r_edge["parts"][2][1], r_edge["parts"][2][2]), (0.0, "not measured"))
    eq("health edge non-git penalty", r_edge["parts"][6][1], 9.0)

    # ---- Grade boundary checks: A>=88, B>=74, C>=58, D>=42, else F
    eq("health boundary 88 -> A", health.score({"test_ratio": 0.10})["grade"], "A")
    eq("health boundary 87 -> B", health.score({"test_ratio": 0.10, "untested_hot": 2})["grade"], "B")
    eq("health boundary 74 -> B", health.score({"test_ratio": 0.0, "untested_hot": 16})["grade"], "B")
    eq("health boundary 73 -> C", health.score({"test_ratio": 0.0, "is_git": False})["grade"], "C")
    eq("health boundary 58 -> C", health.score({"test_ratio": 0.0, "secrets": 2, "untested_hot": 8})["grade"], "C")
    eq("health boundary 57 -> D", health.score({"test_ratio": 0.0, "secrets": 2, "untested_hot": 10})["grade"], "D")
    eq("health boundary 42 -> D", health.score({"test_ratio": 0.0, "secrets": 2, "dup_lines": 200, "loc": 1000, "untested_hot": 10})["grade"], "D")
    eq("health boundary 41 -> F", health.score({"test_ratio": 0.0, "secrets": 2, "dup_lines": 200, "loc": 1000, "untested_hot": 12})["grade"], "F")

    # ---- analyze(ctx) gathering from core + seeded analyzer results
    # src=72, test=15 -> test_ratio=15/72 = 0.208333...
    # Tests: (0.30 - 15/72) * 60 = 5.5
    # Busy files without tests: 1 * 0.5 = 0.5
    # Loose ends: dirty=1 (2) + no remote (4) = 6.0
    # Total raw = 12.0 -> 100 - 12.0 = 88 -> grade A
    core = {
        "id": "fx1234567890",
        "is_git": True,
        "langs": {
            "Python": {"files": 2, "code": 55, "comment": 7, "blank": 6},
            "JavaScript": {"files": 1, "code": 20, "comment": 5, "blank": 3},
            "CSS": {"files": 1, "code": 12, "comment": 2, "blank": 1},
            "Markdown": {"files": 1, "code": 8, "comment": 0, "blank": 0},
        },
        "src": {"files": 3, "lines": 72},
        "test": {"files": 1, "lines": 15},
        "git": {"dirty": 1, "ahead": None, "has_remote": False},
    }
    ctx = ScanContext(
        tmp,
        core,
        [],
        results={
            "tangle": {"functions": [], "files": {}, "totals": {"functions": 0, "over_50_lines": 0, "over_10_score": 0}},
            "duplicates": {"blocks": [], "by_file": {}, "dup_lines": 0},
            "untested": {"untested_hot": [["src/app.py", 40, 4]], "tested": 0, "untested": 3},
            "secrets": {
                "findings": [
                    [".shots/forms/dev_smoke.py", 151, "Password or key in code", "pw-u…(12)"],
                ],
                "big_blobs": [["data/big.bin", 6_000_000]],
            },
            "imports": {"nodes": [], "edges": [], "cycles": [], "external": [], "unresolved": 0},
        },
    )
    ra = health.analyze(ctx)
    eq("health analyze score", ra["score"], 88)
    eq("health analyze grade", ra["grade"], "A")
    eq("health analyze penalties", [p[1] for p in ra["parts"]], [5.5, 0.0, 0.0, 0.5, 0.0, 0.0, 6.0])

    # ---- analyze(ctx) with 0 code lines (docs/data-only folder) -> unscored None ('–'), never fake A
    core_empty = {
        "id": "empty1234567",
        "is_git": False,
        "langs": {"Markdown": {"files": 1, "code": 10, "comment": 0, "blank": 0}},
        "src": {"files": 0, "lines": 0},
        "test": {"files": 0, "lines": 0},
    }
    ctx_empty = ScanContext(tmp, core_empty, [], results={"tangle": None, "secrets": None})
    re_ = health.analyze(ctx_empty)
    eq("health analyze 0-code score is None", re_["score"], None)
    eq("health analyze 0-code grade is None", re_["grade"], None)
    eq("health analyze 0-code drivers", health.drivers_summary(re_), "No source-code files to grade (data or docs only)")

    # ---- analyze(ctx) on real fx-git scan
    # Tests: 5.5, Loose ends: dirty=1 (2) + no remote (4) = 6.0 -> 100 - 11.5 = 88.5 -> 88 A
    fx_root = tmp / "fx"
    build(fx_root)
    fx_core = scan((fx_root / "fx-git").resolve())
    r_fx = health.analyze(ScanContext((fx_root / "fx-git").resolve(), fx_core, []))
    eq("health analyze fx-git score", r_fx["score"], 88)
    eq("health analyze fx-git grade", r_fx["grade"], "A")
    eq("health analyze fx-git penalties", [p[1] for p in r_fx["parts"]], [5.5, 0.0, 0.0, 0.0, 0.0, 0.0, 6.0])
