"""Known-numbers check: scan the fixture folders, then run every e2e/numbers/*.py module.

    python e2e\\check_numbers.py        prints one line per number, exit code 1 if any is wrong

The expected values live in make_fixture.py and each numbers/<name>.py module.
If the code under test disagrees, the code is wrong: never change an expected value to make this pass.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

E2E_DIR = Path(__file__).resolve().parent
REPO_DIR = E2E_DIR.parent
sys.path.insert(0, str(REPO_DIR))
sys.path.insert(0, str(E2E_DIR))
try:
    from codestats.scanner import scan, NOT_CODE      # after the split into a package
except ImportError:
    from dashboard import scan, NOT_CODE              # the single-file version
from make_fixture import build

fails = 0


def eq(label: str, got, want) -> None:
    global fails
    ok = got == want
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {label}: {got!r}" + ("" if ok else f"  (expected {want!r})"))


def _fake_cmd(script_name: str) -> str:
    script = E2E_DIR / script_name
    if script.is_file():
        return json.dumps([sys.executable, str(script)])
    return json.dumps(["codestats-no-such-command"])


def _isolated_env(mod_tmp: Path) -> dict[str, str]:
    return {
        "CODESTATS_DATA": str(mod_tmp / "data"),
        "CODESTATS_DRY_OPEN": "1",
        "CODESTATS_CLAUDE_PROJECTS": str(mod_tmp / "projects"),
        "CODESTATS_GH": _fake_cmd("fake_gh.py"),
        "CODESTATS_AGY": _fake_cmd("fake_agy.py"),
        "FAKE_GH_DIR": str(mod_tmp / "fake_gh"),
        "FAKE_GH_LOGIN": "fixture",
        "FAKE_AGY_DIR": str(mod_tmp / "fake_agy"),
    }


def _restore_env(saved: dict[str, str]) -> None:
    for k in list(os.environ.keys()):
        if k not in saved:
            del os.environ[k]
    os.environ.update(saved)


def _norm_for_cache(d: dict) -> dict:
    """Strip scan timing fields and growth timestamps for cold-vs-warm equality (R30)."""
    out = copy.deepcopy(d)
    for k in ("seconds", "scanned_at", "scanned_ts"):
        out.pop(k, None)
    if isinstance(out.get("git"), dict) and "growth" in out["git"]:
        out["git"]["growth"] = [v for _, v in out["git"]["growth"]]
    return out


def _folder_tuple(folders: dict, key: str) -> tuple | None:
    f = folders.get(key)
    if not isinstance(f, dict):
        return None
    return (f.get("files"), f.get("code"), f.get("comment"), f.get("blank"), f.get("todos"), f.get("churn"))


def _run_number_modules(root_tmp: Path) -> None:
    numbers_dir = E2E_DIR / "numbers"
    if not numbers_dir.is_dir():
        return
    modules = sorted(
        p for p in numbers_dir.glob("*.py")
        if not p.name.startswith("_")
    )
    for mod_path in modules:
        mod_tmp = root_tmp / f"num-{mod_path.stem}"
        mod_tmp.mkdir(parents=True, exist_ok=True)
        saved_env = dict(os.environ)
        os.environ.update(_isolated_env(mod_tmp))
        try:
            spec = importlib.util.spec_from_file_location(f"codestats_numbers_{mod_path.stem}", mod_path)
            if spec is None or spec.loader is None:
                eq(f"{mod_path.stem}: load", None, "module spec")
                continue
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            run_fn = getattr(mod, "run", None)
            if not callable(run_fn):
                eq(f"{mod_path.stem}: run", None, "callable run(eq, tmp)")
                continue
            run_fn(eq, mod_tmp)
        except Exception as ex:
            eq(f"{mod_path.stem}: exception", f"{type(ex).__name__}: {ex}", "no exception")
            traceback.print_exc()
        finally:
            _restore_env(saved_env)


def main() -> int:
    global fails
    fails = 0
    tmp = Path(tempfile.mkdtemp(prefix="codestats-fx-"))
    saved_env = dict(os.environ)
    try:
        core_env_tmp = tmp / "_core_env"
        os.environ.update(_isolated_env(core_env_tmp))

        want = build(tmp)

        # ---- Existing 32 lines (unchanged)
        fx_git = (tmp / "fx-git").resolve()
        d, w = scan(fx_git), want["fx-git"]
        code_langs = {k: v for k, v in d["langs"].items() if k not in NOT_CODE}
        eq("git is_git", d["is_git"], w["is_git"])
        eq("git n_files", d["n_files"], w["n_files"])
        eq("git bytes", d["bytes"], w["bytes"])
        eq("git lines of code", sum(v["code"] for v in code_langs.values()), w["loc"])
        eq("git comment lines", sum(v["comment"] for v in code_langs.values()), w["comments"])
        eq("git code_lines_total", d["code_lines_total"], w["code_lines_total"])
        for lang, (files, code, comment, blank) in w["langs"].items():
            L = d["langs"].get(lang, {})
            eq(f"git {lang}", (L.get("files"), L.get("code"), L.get("comment"), L.get("blank")), (files, code, comment, blank))
        eq("git Markdown lines", d["langs"].get("Markdown", {}).get("code"), w["markdown_lines"])
        eq("git source files, lines", (d["src"]["files"], d["src"]["lines"]), w["src"])
        eq("git test files, lines", (d["test"]["files"], d["test"]["lines"]), w["test"])
        eq("git test ratio", round(d["test"]["lines"] / max(1, d["src"]["lines"]), 3), w["test_ratio"])
        eq("git todo_total", d["todo_total"], w["todo_total"])
        eq("git todo_kinds", dict(d["todo_kinds"]), w["todo_kinds"])
        eq("git dependencies", sum(n for _, n, _ in d["deps"]), w["deps_total"])
        gi = d["git"]
        eq("git commits_total", gi["commits_total"], w["commits_total"])
        eq("git commits_26w", gi["commits_26w"], w["commits_26w"])
        eq("git branch", gi["branch"], w["branch"])
        eq("git uncommitted files", gi["dirty"], w["dirty"])
        churn = {p: n for n, p, _ in gi["churn"]}
        for path, n in w["churn"].items():
            eq(f"git churn {path}", churn.get(path), n)
        eq("git weekday counts", list(gi["weekday"]), w["weekday"])
        eq("git growth ends at today's size", gi["growth"][-1][1], w["code_lines_total"])
        eq("git growth starts at 0", gi["growth"][0][1], 0)
        eq("git top hotspot", d["hotspots"][0]["path"], w["top_hotspot"])

        fx_plain = (tmp / "fx-plain").resolve()
        dp, wp = scan(fx_plain), want["fx-plain"]
        code_langs = {k: v for k, v in dp["langs"].items() if k not in NOT_CODE}
        eq("plain is_git", dp["is_git"], wp["is_git"])
        eq("plain has no git block", "git" in dp, False)
        eq("plain n_files", dp["n_files"], wp["n_files"])
        eq("plain lines of code", sum(v["code"] for v in code_langs.values()), wp["loc"])
        eq("plain comment lines", sum(v["comment"] for v in code_langs.values()), wp["comments"])
        eq("plain todo_total", dp["todo_total"], wp["todo_total"])

        # ---- C 2 new scanner checks on fx-git
        expected_cid = hashlib.sha1(str(fx_git).lower().encode()).hexdigest()[:12]
        eq("git schema", d.get("schema"), 2)
        eq("git id", d.get("id"), expected_cid)
        eq("git scanned_ts numeric", isinstance(d.get("scanned_ts"), (int, float)), True)
        eq("git len(files)", len(d.get("files", [])), 4)
        eq("git files sorted paths", [f[0] for f in d.get("files", [])],
           ["src/app.py", "src/ui/style.css", "src/util.js", "tests/test_app.py"])
        folders = d.get("folders", {})
        eq("git folders['']", _folder_tuple(folders, ""), (4, 87, 14, 10, 3, 9))
        eq("git folders['src']", _folder_tuple(folders, "src"), (3, 72, 13, 8, 3, 8))
        eq("git folders['src/ui']", _folder_tuple(folders, "src/ui"), (1, 12, 2, 1, 0, 1))
        eq("git folders['tests']", _folder_tuple(folders, "tests"), (1, 15, 1, 2, 0, 1))
        _MISSING = object()
        eq("git has_remote", gi.get("has_remote", _MISSING), False)
        eq("git origin", gi.get("origin", _MISSING), None)
        eq("git default_branch", gi.get("default_branch", _MISSING), "main")
        eq("git upstream", gi.get("upstream", _MISSING), None)
        eq("git ahead", gi.get("ahead", _MISSING), None)
        eq("git behind", gi.get("behind", _MISSING), None)
        eq("git unpushed", gi.get("unpushed", _MISSING), [])
        eq("git stashes", gi.get("stashes", _MISSING), 0)
        eq("git changes", gi.get("changes", _MISSING), [["??", "notes.txt"]])
        eq("git changes_ts set", isinstance(gi.get("changes_ts", _MISSING), (int, float)), True)
        eq("git last_ts int", isinstance(gi.get("last_ts", _MISSING), int), True)
        eq("git branches", [(b[0], b[4], b[5]) for b in gi.get("branches", [])], [("main", True, 0)])
        eq("git worktrees", gi.get("worktrees", _MISSING), [])

        # ---- C 2 new scanner checks on fx-plain
        eq("plain schema", dp.get("schema"), 2)
        eq("plain len(files)", len(dp.get("files", [])), 1)
        eq("plain folders['']", _folder_tuple(dp.get("folders", {}), ""), (1, 5, 1, 1, 0, 0))

        # ---- C 2 new scanner checks on fx-ahead
        fx_ahead = (tmp / "fx-ahead").resolve()
        da, wa = scan(fx_ahead), want["fx-ahead"]
        ga = da.get("git", {})
        eq("ahead has_remote", ga.get("has_remote"), wa["has_remote"])
        eq("ahead origin set", bool(ga.get("origin")), True)
        eq("ahead upstream", ga.get("upstream"), wa["upstream"])
        eq("ahead ahead", ga.get("ahead"), wa["ahead"])
        eq("ahead behind", ga.get("behind"), wa["behind"])
        eq("ahead unpushed subjects", [u[1] for u in ga.get("unpushed", [])], wa["unpushed_subjects"])
        eq("ahead default_branch", ga.get("default_branch"), wa["default_branch"])
        eq("ahead branches", [(b[0], b[4], b[5]) for b in ga.get("branches", [])], wa["branches"])
        wts = ga.get("worktrees", [])
        eq("ahead worktrees branches", [wt[1] for wt in wts], wa["worktrees"])
        eq("ahead worktrees forward slash", all("\\" not in wt[0] for wt in wts) and len(wts) == 1, True)
        eq("ahead dirty", ga.get("dirty", _MISSING), wa["dirty"])
        eq("ahead changes", ga.get("changes", _MISSING), [])
        eq("ahead changes_ts", ga.get("changes_ts", _MISSING), None)

        # ---- C 2 file_cache checks (warm equals cold; edit updates count)
        file_cache: dict = {}
        try:
            c1 = scan(fx_git, file_cache=file_cache)
            c2 = scan(fx_git, file_cache=file_cache)
            eq("cache warm equals cold", _norm_for_cache(c2), _norm_for_cache(c1))
            eq("cache holds non-code file", "README.md" in file_cache, True)
            app_py = fx_git / "src" / "app.py"
            app_py.write_text(app_py.read_text(encoding="utf-8") + "extra1 = 1\nextra2 = 2\n", encoding="utf-8")
            c3 = scan(fx_git, file_cache=file_cache)
            c3_loc = sum(v["code"] for k, v in c3["langs"].items() if k not in NOT_CODE)
            eq("cache after edit loc", c3_loc, 89)
            eq("cache after edit folders[''] code", c3.get("folders", {}).get("", {}).get("code"), 89)
        except TypeError as ex:
            eq("cache scan accepts file_cache", f"TypeError: {ex}", "no TypeError")

        _restore_env(saved_env)
        _run_number_modules(tmp)
    finally:
        _restore_env(saved_env)
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{'ALL PASS' if not fails else str(fails) + ' FAILED'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
