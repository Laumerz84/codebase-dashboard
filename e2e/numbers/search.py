"""Known-numbers check for codestats.search (CONTRACTS 9, R39, W19-7..W19-12)."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

E2E_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = E2E_DIR.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))
if str(E2E_DIR) not in sys.path:
    sys.path.insert(0, str(E2E_DIR))

from make_fixture import commit, new_repo, write  # noqa: E402
from codestats import brief, scanner, search, store, ui  # noqa: E402


def _save_core(root: Path) -> str:
    core = scanner.scan(root.resolve())
    cid = store.codebase_id(str(root.resolve()))
    store.remember(str(root.resolve()))
    store.save_json(cid, "core", core)
    return cid


def run(eq, tmp: Path) -> None:
    tmp = Path(tmp)

    # 1. alpha-git: scanned git repository with tracked, untracked, ignored, binary, long, and 60-hit lines
    alpha = new_repo(tmp / "alpha-git")
    write(alpha / ".gitignore", "ignored/\n")
    write(alpha / "ignored" / "skip.py", 'x = "NEEDLE_TOKEN ignored"\n')
    write(alpha / "bin" / "data.bin", b"\x00\x01NEEDLE_TOKEN\x02\x00")
    long_line = ("x" * 220) + "LONG_MATCH_XYZ" + ("y" * 250)
    app_lines = [
        "# header",
        'a = "needle_token one"',
        'b = "--opt[1]"',
        "c = 3",
        'd = "NEEDLE_TOKEN two"',
        long_line,
        *[f"m{i} = 'MANY_HITS_TOK_{i}'" for i in range(60)],
    ]
    write(alpha / "src" / "app.py", "\n".join(app_lines) + "\n")
    write(alpha / "src" / "caf\u00e9.py", 'c = "NON_ASCII_TOK"\n')
    commit(alpha, "initial alpha")
    write(alpha / "notes.txt", "untracked Needle_Token line\n")
    alpha_cid = _save_core(alpha)

    # 2. beta-plain: scanned non-git folder (searches core["files"] only, not README.md)
    beta = tmp / "beta-plain"
    beta_lines = [
        "# beta plain",
        'v = "--opt[1]"',
        'hit = "Needle_Token plain"',
        *[f"p{i} = 'MANY_HITS_TOK_{i}'" for i in range(65)],
    ]
    write(beta / "main.py", "\n".join(beta_lines) + "\n")
    write(beta / "README.md", "NEEDLE_TOKEN in markdown\n")
    beta_cid = _save_core(beta)

    # 3. gamma-unscanned: git repo remembered without core.json (W19-9: runs git grep via .git)
    gamma = new_repo(tmp / "gamma-unscanned")
    write(gamma / "unscanned.py", 'u = "UNSCANNED_GIT_TOK"\n')
    commit(gamma, "initial gamma")
    gamma_cid = store.codebase_id(str(gamma.resolve()))
    store.remember(str(gamma.resolve()))

    # 4. delta-unscanned-plain: non-git folder remembered without core.json (W19-9: skipped)
    delta = tmp / "delta-unscanned-plain"
    write(delta / "plain.py", 'p = "UNSCANNED_PLAIN_TOK"\n')
    store.remember(str(delta.resolve()))

    # 5. missing-folder: remembered path that does not exist on disk (skipped)
    missing = tmp / "missing-folder"
    store.remember(str(missing.resolve()))

    # ---- Declared hits across two fixture codebases (case-insensitive, untracked, ignored/binary excluded)
    res = search.search("needle_token")
    eq("search needle q", res.get("q"), "needle_token")
    eq("search needle seconds float", isinstance(res.get("seconds"), float) and res["seconds"] >= 0.0, True)
    eq("search needle group order", [(g["cid"], g["name"], g["more"]) for g in res["groups"]], [
        (alpha_cid, "alpha-git", 0),
        (beta_cid, "beta-plain", 0),
    ])
    eq("search needle alpha hits", res["groups"][0]["hits"], [
        ["notes.txt", 1, "untracked Needle_Token line"],
        ["src/app.py", 2, 'a = "needle_token one"'],
        ["src/app.py", 5, 'd = "NEEDLE_TOKEN two"'],
    ])
    eq("search needle beta hits", res["groups"][1]["hits"], [
        ["main.py", 3, 'hit = "Needle_Token plain"'],
    ])

    # ---- Leading dash and regex metacharacters treated as plain text (-F -e)
    lit = search.search("--opt[1]")
    eq("search literal dash/regex", [(g["cid"], g["hits"]) for g in lit["groups"]], [
        (alpha_cid, [["src/app.py", 3, 'b = "--opt[1]"']]),
        (beta_cid, [["main.py", 2, 'v = "--opt[1]"']]),
    ])

    # ---- Non-ASCII path via -c core.quotepath=false (W19-12)
    na = search.search("NON_ASCII_TOK")
    eq("search non-ascii path", na["groups"][0]["hits"] if na["groups"] else [], [
        ["src/caf\u00e9.py", 1, 'c = "NON_ASCII_TOK"'],
    ])

    # ---- Query matching nothing and queries under 2 chars (W19-10)
    eq("search no match", search.search("NO_SUCH_SYMBOL_999")["groups"], [])
    eq("search 1 char", search.search("x")["groups"], [])
    eq("search empty", search.search("")["groups"], [])
    eq("search spaces only", search.search("   ")["groups"], [])

    # ---- Scope filtering (W19-10)
    scoped = search.search("needle_token", scope=beta_cid)
    eq("search single scope", [(g["cid"], len(g["hits"])) for g in scoped["groups"]], [(beta_cid, 1)])
    empty_scope = search.search("needle_token", scope="")
    eq("search empty scope == all", [g["cid"] for g in empty_scope["groups"]], [alpha_cid, beta_cid])
    eq("search unknown scope", search.search("needle_token", scope="000000000000")["groups"], [])

    # ---- 50-hit cap, more, total-hits group sort, and global limit (W19-7)
    many = search.search("MANY_HITS_TOK")
    eq("search 50-cap order and more", [(g["cid"], len(g["hits"]), g["more"]) for g in many["groups"]], [
        (beta_cid, 50, 15),
        (alpha_cid, 50, 10),
    ])
    eq("search 50-cap beta first and last line", (many["groups"][0]["hits"][0][1], many["groups"][0]["hits"][-1][1]), (4, 53))
    eq("search 50-cap alpha first and last line", (many["groups"][1]["hits"][0][1], many["groups"][1]["hits"][-1][1]), (7, 56))

    lim60 = search.search("MANY_HITS_TOK", limit=60)
    eq("search limit=60 truncates second group", [(g["cid"], len(g["hits"]), g["more"]) for g in lim60["groups"]], [
        (beta_cid, 50, 15),
        (alpha_cid, 10, 50),
    ])
    lim50 = search.search("MANY_HITS_TOK", limit=50)
    eq("search limit=50 omits zero-hit group", [(g["cid"], len(g["hits"]), g["more"]) for g in lim50["groups"]], [
        (beta_cid, 50, 15),
    ])

    # ---- 200-char centered snippet for match past col 180 (W19-8)
    long_res = search.search("LONG_MATCH_XYZ")
    long_text = long_res["groups"][0]["hits"][0][2] if long_res["groups"] else ""
    eq("search long line == 200", len(long_text), 200)
    eq("search long line keeps match", "LONG_MATCH_XYZ" in long_text and long_text.startswith("\u2026") and long_text.endswith("\u2026"), True)

    # ---- Unscanned folders (W19-9)
    ug = search.search("UNSCANNED_GIT_TOK")
    eq("search unscanned git", [(g["cid"], g["hits"]) for g in ug["groups"]], [
        (gamma_cid, [["unscanned.py", 1, 'u = "UNSCANNED_GIT_TOK"']]),
    ])
    eq("search unscanned plain skipped", search.search("UNSCANNED_PLAIN_TOK")["groups"], [])

    # ---- rebuild_palette() (CONTRACTS 9, R39, W19-11)
    orig_brief_load = brief.load

    def _fake_brief_load(cid: str) -> dict:
        if cid == alpha_cid:
            return {
                "about": {
                    "at": 1000.0,
                    "head": "abc",
                    "data": {
                        "one_liner": "Alpha demo",
                        "what_it_does": [],
                        "features": [{"name": "Live Search", "what": "Fast grep"}],
                        "how_to_run": [],
                        "reusable_parts": [{"name": "Line Clipper", "where": "src/app.py", "what": "Clips lines"}],
                        "state": "ready",
                    },
                },
                "week": None,
            }
        return {"about": None, "week": None}

    brief.load = _fake_brief_load
    try:
        pal = search.rebuild_palette()
    finally:
        brief.load = orig_brief_load

    saved_pal = store.load_global("palette")
    eq("palette saved matches return", saved_pal == pal, True)
    items = pal.get("items", [])

    # Verify section ordering: codebase -> page -> feature -> part -> file
    order_rank = {"codebase": 0, "page": 1, "feature": 2, "part": 3, "file": 4}
    ranks = [order_rank.get(it[0], 99) for it in items]
    eq("palette kind order monotonic", ranks == sorted(ranks), True)

    # Verify codebase items (5 remembered folders, sorted by name)
    cb_items = [it for it in items if it[0] == "codebase"]
    eq("palette codebase count", len(cb_items), 5)
    eq("palette alpha codebase item", cb_items[0], ["codebase", "alpha-git", str(alpha.resolve()), f"/c/{alpha_cid}"])

    # Verify global page items and per-codebase ui.TABS items
    page_items = [it for it in items if it[0] == "page"]
    eq("palette global pages", page_items[:6], [
        ["page", "Home", "Global", "/"],
        ["page", "Search", "Global", "/search"],
        ["page", "Parts bin", "Global", "/parts"],
        ["page", "Shared code", "Global", "/shared"],
        ["page", "Lobbies", "Global", "/lobbies"],
        ["page", "Settings", "Global", "/settings"],
    ])
    alpha_pages = [it for it in page_items[6:] if it[2] == "alpha-git"]
    eq("palette alpha tab count", len(alpha_pages), len(ui.TABS))
    eq("palette alpha overview url", alpha_pages[0], ["page", "Overview", "alpha-git", f"/c/{alpha_cid}"])
    eq("palette alpha loose label", alpha_pages[8], ["page", "Loose ends", "alpha-git", f"/c/{alpha_cid}/loose"])

    # Verify feature and part items
    feat_items = [it for it in items if it[0] == "feature"]
    part_items = [it for it in items if it[0] == "part"]
    eq("palette feature items", feat_items, [
        ["feature", "Live Search", "alpha-git \u00b7 Fast grep", f"/c/{alpha_cid}"],
    ])
    eq("palette part items", part_items, [
        ["part", "Line Clipper", "alpha-git \u00b7 src/app.py", f"/c/{alpha_cid}"],
    ])

    # Verify file items (alpha has src/app.py and src/café.py; beta has main.py)
    file_items = [it for it in items if it[0] == "file"]
    eq("palette file items", file_items, [
        ["file", "src/app.py", "alpha-git", f"/c/{alpha_cid}/file?path=src/app.py"],
        ["file", "src/caf\u00e9.py", "alpha-git", f"/c/{alpha_cid}/file?path=src/caf%C3%A9.py"],
        ["file", "main.py", "beta-plain", f"/c/{beta_cid}/file?path=main.py"],
    ])

    # Verify round-robin cap distributes file slots across codebases (W19-11)
    orig_cap = search._MAX_PALETTE_FILES
    search._MAX_PALETTE_FILES = 2
    try:
        capped_pal = search.rebuild_palette()
    finally:
        search._MAX_PALETTE_FILES = orig_cap
    capped_files = [it for it in capped_pal.get("items", []) if it[0] == "file"]
    eq("palette file round-robin cap", [(it[1], it[2]) for it in capped_files], [
        ("src/app.py", "alpha-git"),
        ("main.py", "beta-plain"),
    ])


if __name__ == "__main__":
    fails = 0

    def _eq(label: str, got, want) -> None:
        global fails
        ok = got == want
        fails += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {label}: {got!r}" + ("" if ok else f"  (expected {want!r})"))

    with tempfile.TemporaryDirectory(prefix="codestats-search-") as td:
        old = os.environ.get("CODESTATS_DATA")
        os.environ["CODESTATS_DATA"] = str(Path(td) / "data")
        try:
            run(_eq, Path(td))
        finally:
            if old is None:
                os.environ.pop("CODESTATS_DATA", None)
            else:
                os.environ["CODESTATS_DATA"] = old
    print(f"\n{'ALL PASS' if not fails else str(fails) + ' FAILED'}")
    sys.exit(1 if fails else 0)
