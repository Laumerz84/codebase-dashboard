"""Known-numbers check for codestats.analyzers.duplicates and codestats.shared (C 6.4, C 7, R8, W11)."""
from __future__ import annotations

import shutil
from pathlib import Path

from codestats import context, scanner, shared, store
from codestats.analyzers import duplicates
from make_fixture import write


def _lines(prefix: str, start: int, count: int) -> list[str]:
    return [f"{prefix}_{i:02d} = {1000 + i}" for i in range(start, start + count)]


def _run_dup(root: Path) -> tuple[str, dict]:
    core = scanner.scan(root.resolve())
    cid = core["id"]
    ctx = context.ScanContext(root.resolve(), core, [], cid=cid)
    return cid, duplicates.analyze(ctx)


def run(eq, tmp: Path) -> None:
    # ---- 1. Single-codebase duplicates: cross-file, within-file, comments/blanks,
    #         <60-char window skip, >500-char raw line skip, non-overlapping check, .bat REM/::
    repo_a = tmp / "repo_a"
    alpha = _lines("alpha_val", 1, 8)     # 8 lines, ~19 chars each -> 6-line window ~114 >= 60
    inner = _lines("inner_val", 1, 6)     # 6 lines, ~19 chars each -> 1 window ~114 >= 60

    write(
        repo_a / "a.py",
        "\n".join(
            [
                "# header comment",
                "",
                *alpha,                   # lines 3..10 (8 norm lines)
                "unique_a_sep = 1",       # line 11
                *inner,                   # lines 12..17 (6 norm lines)
                "unique_a_mid = 2",       # line 18
                *inner,                   # lines 19..24 (6 norm lines)
            ]
        )
        + "\n",
    )
    write(
        repo_a / "b.py",
        "\n".join(
            [
                "preamble_b = 999",       # line 1
                *alpha[:4],               # lines 2..5
                "# interleaved comment",  # line 6 (dropped)
                "",                       # line 7 (dropped)
                *alpha[4:],               # lines 8..11
            ]
        )
        + "\n",
    )
    # Short window (< 60 chars total across 6 stripped lines: 6 * 5 = 30 < 60) -> 0 blocks
    short6 = ["a = 1", "b = 2", "c = 3", "d = 4", "e = 5", "f = 6"]
    write(repo_a / "short_win.py", "\n".join(short6) + "\n")
    write(repo_a / "short_win2.py", "\n".join(short6) + "\n")

    # Raw line > 500 chars (even in a comment) -> whole file skipped
    long_comment = "// " + ("x" * 500)    # 503 chars > 500
    js_body = [f"const item_{i} = {2000 + i};" for i in range(8)]
    write(repo_a / "minified.js", "\n".join([long_comment, *js_body]) + "\n")
    write(repo_a / "minified2.js", "\n".join([long_comment, *js_body]) + "\n")

    # 11 identical lines -> cannot form two non-overlapping 6-line places -> 0 blocks
    write(repo_a / "self_overlap.py", "\n".join(["repeat_line_val = 12345"] * 11) + "\n")

    # 12 identical lines -> exactly one non-overlapping pair (lines 1..6 and 7..12)
    write(repo_a / "self_repeat12.py", "\n".join(["twelve_line_val = 99999"] * 12) + "\n")

    # Batch REM / :: line-comment stripping
    bat_lines = [f"SET VAR_{i}=VALUE_12345" for i in range(1, 7)]
    write(repo_a / "batch_a.bat", "\n".join(bat_lines) + "\n")
    write(
        repo_a / "batch_b.bat",
        "\n".join(["REM ignored header", ":: also ignored", *bat_lines]) + "\n",
    )

    cid_a, res_a = _run_dup(repo_a)
    eq("dup NAME", duplicates.NAME, "duplicates")
    eq("dup VERSION", duplicates.VERSION, 1)
    eq("dup omits hashes key", "hashes" in res_a, False)
    expected_blocks_a = [
        ["a.py", 3, "b.py", 2, 8],
        ["a.py", 12, "a.py", 19, 6],
        ["batch_a.bat", 1, "batch_b.bat", 3, 6],
        ["self_repeat12.py", 1, "self_repeat12.py", 7, 6],
    ]
    eq("dup repo_a blocks", res_a["blocks"], expected_blocks_a)
    expected_by_file_a = {
        "a.py": 20,
        "b.py": 8,
        "batch_a.bat": 6,
        "batch_b.bat": 6,
        "self_repeat12.py": 12,
    }
    eq("dup repo_a by_file", res_a["by_file"], expected_by_file_a)
    eq("dup repo_a dup_lines", res_a["dup_lines"], 52)

    pf_a = context.load_per_file(cid_a, "duplicates", version=duplicates.VERSION)
    eq("dup per_file has a.py windows", len(pf_a.get("a.py", [])) > 0, True)
    eq("dup per_file skips minified.js", pf_a.get("minified.js"), [])

    # ---- 2. Multi-file overlap: unique duplicated lines per file (no double-counting)
    repo_c = tmp / "repo_c"
    ten = _lines("shared_ten", 1, 10)
    write(repo_c / "x.py", "\n".join(ten) + "\n")
    write(repo_c / "y.py", "\n".join(ten) + "\n")
    write(repo_c / "z.py", "\n".join(ten) + "\n")
    _, res_c = _run_dup(repo_c)
    eq(
        "dup 3-file blocks",
        res_c["blocks"],
        [
            ["x.py", 1, "y.py", 1, 10],
            ["x.py", 1, "z.py", 1, 10],
            ["y.py", 1, "z.py", 1, 10],
        ],
    )
    eq("dup 3-file by_file unique", res_c["by_file"], {"x.py": 10, "y.py": 10, "z.py": 10})
    eq("dup 3-file dup_lines unique", res_c["dup_lines"], 30)

    # ---- 2b. Same-file 3 back-to-back copies of a 10-line block (non-overlapping split)
    repo_triple = tmp / "repo_triple"
    blk10 = _lines("back_to_back", 1, 10)
    write(repo_triple / "triple.py", "\n".join([*blk10, *blk10, *blk10]) + "\n")
    _, res_t = _run_dup(repo_triple)
    eq(
        "dup triple back-to-back blocks",
        res_t["blocks"],
        [
            ["triple.py", 1, "triple.py", 11, 10],
            ["triple.py", 1, "triple.py", 21, 10],
            ["triple.py", 11, "triple.py", 21, 10],
        ],
    )
    eq("dup triple back-to-back by_file", res_t["by_file"], {"triple.py": 30})
    eq("dup triple back-to-back dup_lines", res_t["dup_lines"], 30)

    # ---- 2c. Top-100 cap: 15 identical 6-line files -> 105 pairs, capped to 100, dup_lines covers all 15
    repo_cap = tmp / "repo_cap"
    cap6 = _lines("cap_block_line", 1, 6)
    for idx in range(15):
        write(repo_cap / f"f{idx:02d}.py", "\n".join(cap6) + "\n")
    _, res_cap = _run_dup(repo_cap)
    eq("dup top-100 cap len", len(res_cap["blocks"]), 100)
    eq("dup top-100 cap dup_lines all files", res_cap["dup_lines"], 90)
    eq("dup top-100 cap by_file count", len(res_cap["by_file"]), 15)

    # ---- 3. Cross-codebase shared.rebuild() (C 7, W11-12)
    empty_doc = shared.rebuild()
    eq("shared empty blocks", empty_doc.get("blocks"), [])

    proj1 = tmp / "proj1"
    proj2 = tmp / "proj2"
    proj3 = tmp / "proj3"
    proj_missing = tmp / "proj_missing"
    proj_unscanned = tmp / "proj_unscanned"

    big15 = _lines("shared_big", 1, 15)
    ext5 = _lines("shared_ext", 16, 5)
    small9 = _lines("only_nine", 1, 9)
    vend12 = _lines("vendor_blk", 1, 12)
    stat12 = [f"const static_val_{i:02d} = {3000 + i};" for i in range(1, 13)]
    static_file10 = _lines("static_fname", 1, 10)
    miss12 = _lines("missing_blk", 1, 12)

    write(proj1 / "lib" / "common.py", "\n".join([*big15, *ext5]) + "\n")
    write(proj1 / "lib" / "small9.py", "\n".join(small9) + "\n")
    write(proj1 / "vendor" / "vend.py", "\n".join(vend12) + "\n")
    write(proj1 / "pkg" / "vendor" / "nested.py", "\n".join(vend12) + "\n")
    write(proj1 / "static" / "app.js", "\n".join(stat12) + "\n")
    write(proj1 / "static.py", "\n".join(static_file10) + "\n")  # filename, NOT folder -> kept
    write(proj1 / "lib" / "also_miss.py", "\n".join(miss12) + "\n")

    write(proj2 / "src" / "copy.py", "\n".join(["# leading comment", *big15, *ext5]) + "\n")
    write(proj2 / "src" / "small9.py", "\n".join(small9) + "\n")
    write(proj2 / "src" / "vend_copy.py", "\n".join(vend12) + "\n")
    write(proj2 / "src" / "static_copy.js", "\n".join(stat12) + "\n")
    write(proj2 / "static.py", "\n".join(static_file10) + "\n")

    write(proj3 / "pkg" / "partial.py", "\n".join(big15) + "\n")
    write(proj3 / "third_party" / "tp.py", "\n".join(vend12) + "\n")

    write(proj_missing / "gone.py", "\n".join(miss12) + "\n")
    write(proj_unscanned / "never.py", "\n".join(big15) + "\n")

    for p in (proj1, proj2, proj3, proj_missing, proj_unscanned):
        store.remember(str(p.resolve()))

    cid1, _ = _run_dup(proj1)
    cid2, _ = _run_dup(proj2)
    cid3, _ = _run_dup(proj3)
    _run_dup(proj_missing)
    shutil.rmtree(proj_missing)

    doc = shared.rebuild()
    eq("shared at numeric", isinstance(doc.get("at"), (int, float)), True)
    saved = store.load_global("shared")
    eq("shared saved globally", saved, doc)

    want_20 = sorted([[cid1, "lib/common.py", 1], [cid2, "src/copy.py", 2]])
    want_15 = sorted(
        [[cid1, "lib/common.py", 1], [cid2, "src/copy.py", 2], [cid3, "pkg/partial.py", 1]]
    )
    want_10 = sorted([[cid1, "static.py", 1], [cid2, "static.py", 1]])
    eq(
        "shared blocks",
        doc.get("blocks"),
        [
            {"lines": 20, "where": want_20},
            {"lines": 15, "where": want_15},
            {"lines": 10, "where": want_10},
        ],
    )
