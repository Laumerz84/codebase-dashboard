"""Known-numbers check for codestats.gitlog (CONTRACTS 3, R5, R31)."""
from __future__ import annotations

from pathlib import Path

from make_fixture import commit, new_repo, py, run_git, write


def run(eq, tmp: Path) -> None:
    from codestats.gitlog import load_commits

    # ---- 1. Main 5-commit repository (CONTRACTS 3 + R5)
    repo = new_repo(tmp / "repo")
    t0 = 1_700_000_000

    # c1: plain commit (1 comment + 10 code + 1 blank = 12 lines)
    write(repo / "src" / "app.py", py(10, ["init"], 1))
    commit(repo, "c1 initial", when=t0)

    # c2: AI co-author trailer (+4 code lines)
    write(repo / "src" / "app.py", py(14, ["init"], 1))
    commit(
        repo,
        "c2 ai helper\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>",
        when=t0 + 3600,
    )

    # c3: human co-author trailer (-2 code lines)
    write(repo / "src" / "app.py", py(12, ["init"], 1))
    commit(
        repo,
        "c3 human helper\n\nCo-Authored-By: Pat <p@x.invalid>",
        when=t0 + 7200,
    )

    # c4: subdirectory rename (src/app.py -> src/main.py)
    run_git(repo, "mv", "src/app.py", "src/main.py")
    commit(repo, "c4 rename", when=t0 + 10800)

    # c5: binary file
    write(repo / "data" / "blob.bin", b"\x00\x01\x02\x03" * 256)
    commit(repo, "c5 binary", when=t0 + 14400)

    res = load_commits(repo)
    commits = res["commits"]
    eq("gitlog v", res["v"], 1)
    eq("gitlog head length", len(res["head"]), 40)
    eq("gitlog count", len(commits), 5)
    eq("gitlog subjects in order", [c["subject"] for c in commits], [
        "c1 initial", "c2 ai helper", "c3 human helper", "c4 rename", "c5 binary",
    ])
    eq("gitlog timestamps", [c["ts"] for c in commits], [
        t0, t0 + 3600, t0 + 7200, t0 + 10800, t0 + 14400,
    ])
    eq("gitlog authors", [c["author"] for c in commits], ["Fixture"] * 5)
    eq("gitlog helpers", [c["helper"] for c in commits], [
        "", "Claude Opus 5.5", "Pat", "", "",
    ])
    eq("gitlog ai flags", [c["ai"] for c in commits], [
        False, True, False, False, False,
    ])
    eq("gitlog c1 files", commits[0]["files"], [[12, 0, "src/app.py"]])
    eq("gitlog c2 files", commits[1]["files"], [[4, 0, "src/app.py"]])
    eq("gitlog c3 files", commits[2]["files"], [[0, 2, "src/app.py"]])
    eq("gitlog c4 files (renamed new path)", commits[3]["files"], [[0, 0, "src/main.py"]])
    eq("gitlog c4 renames", commits[3]["renames"], [["src/app.py", "src/main.py"]])
    eq("gitlog c5 files (binary 0,0)", commits[4]["files"], [[0, 0, "data/blob.bin"]])
    eq("gitlog non-rename commits have empty renames", [
        commits[i]["renames"] for i in (0, 1, 2, 4)
    ], [[], [], [], []])

    # ---- 2. Incremental prev: unchanged HEAD
    eq("gitlog prev unchanged equals full", load_commits(repo, prev=res), res)

    # ---- 3. Incremental prev: linear commit with lowercase trailer, subject cap, cross-dir rename + edit
    long_subj = "x" * 240
    (repo / "core").mkdir(parents=True, exist_ok=True)
    run_git(repo, "mv", "src/main.py", "core/main.py")
    write(repo / "core" / "main.py", py(13, ["init"], 1))
    commit(
        repo,
        f"{long_subj}\n\nCo-authored-by: Gemini Pro <g@x.invalid>\nCo-Authored-By: Second <s@x.invalid>",
        when=t0 + 18000,
    )
    res6_inc = load_commits(repo, prev=res)
    res6_full = load_commits(repo)
    eq("gitlog prev linear equals full", res6_inc, res6_full)
    c6 = res6_full["commits"][-1]
    eq("gitlog subject capped at 200", len(c6["subject"]), 200)
    eq("gitlog lowercase first trailer helper", c6["helper"], "Gemini Pro")
    eq("gitlog lowercase trailer ai", c6["ai"], True)
    eq("gitlog cross-dir rename+edit files", c6["files"], [[1, 0, "core/main.py"]])
    eq("gitlog cross-dir rename+edit renames", c6["renames"], [["src/main.py", "core/main.py"]])

    # ---- 4. Merge commit (files=[], renames=[]) and prev equivalence across merge with older branch commit
    c1_hash = commits[0]["h"]
    run_git(repo, "checkout", "-q", "-b", "side", c1_hash)
    write(repo / "side.py", py(3, [], 0))
    commit(repo, "side older commit", when=t0 + 1800)
    run_git(repo, "checkout", "-q", "main")
    run_git(repo, "merge", "-q", "--no-ff", "side", "-m", "merge side", when=t0 + 21600)

    res_merge_full = load_commits(repo)
    res_merge_inc = load_commits(repo, prev=res6_full)
    eq("gitlog prev across merge equals full", res_merge_inc, res_merge_full)
    last_c = res_merge_full["commits"][-1]
    eq("gitlog merge subject", last_c["subject"], "merge side")
    eq("gitlog merge files empty", last_c["files"], [])
    eq("gitlog merge renames empty", last_c["renames"], [])

    # ---- 5. Non-ancestor prev falls back to full reload
    stale_prev = {"v": 1, "head": "0" * 40, "commits": []}
    eq("gitlog stale prev equals full", load_commits(repo, prev=stale_prev), res_merge_full)

    # ---- 6. Non-repository and empty repository
    plain = tmp / "not-a-repo"
    plain.mkdir()
    eq("gitlog non-repo", load_commits(plain), {"v": 1, "head": "", "commits": []})

    empty = new_repo(tmp / "empty-repo")
    eq("gitlog empty repo", load_commits(empty), {"v": 1, "head": "", "commits": []})

    # ---- 7. Antigravity transcript attribution for trailer-less commits
    import json
    import os
    from datetime import datetime, timezone

    agy_repo = new_repo(tmp / "agy-repo")
    brain_root = tmp / "fake-brain"
    t_agy = 1_750_000_000

    # Commit 1: outside any Antigravity session -> plain human commit
    write(agy_repo / "a.py", py(3, [], 0))
    commit(agy_repo, "human before session", when=t_agy - 3600)

    # Commit 2: during active Antigravity session referencing agy_repo -> attributed to Antigravity
    write(agy_repo / "a.py", py(5, [], 0))
    commit(agy_repo, "agy during active turn", when=t_agy + 45)

    # Commit 3: outside turn window, but its [main <hash>] output appears in another transcript -> attributed
    write(agy_repo / "a.py", py(7, [], 0))
    commit(agy_repo, "agy matched by commit hash", when=t_agy + 7200)

    # Commit 4: human Co-Authored-By trailer during active window -> keeps human helper, ai=False
    write(agy_repo / "a.py", py(8, [], 0))
    commit(
        agy_repo,
        "human pair\n\nCo-Authored-By: Pat <p@x.invalid>",
        when=t_agy + 60,
    )

    old_brain = os.environ.get("CODESTATS_AGY_BRAIN")
    try:
        os.environ["CODESTATS_AGY_BRAIN"] = ""
        pre_commits = load_commits(agy_repo)["commits"]
        c3_hash = pre_commits[2]["h"]

        iso_start = datetime.fromtimestamp(t_agy, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        iso_end = datetime.fromtimestamp(t_agy + 30, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        tr1 = brain_root / "conv-1" / ".system_generated" / "logs" / "transcript.jsonl"
        tr1.parent.mkdir(parents=True, exist_ok=True)
        tr1.write_text(
            json.dumps({"step_index": 0, "created_at": iso_start, "content": f"Active Workspaces:\n- {agy_repo}"})
            + "\n"
            + json.dumps({"step_index": 1, "created_at": iso_end, "content": "Edited a.py"})
            + "\n",
            encoding="utf-8",
        )

        iso_other = datetime.fromtimestamp(t_agy + 7200, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        tr2 = brain_root / "conv-2" / ".system_generated" / "logs" / "transcript.jsonl"
        tr2.parent.mkdir(parents=True, exist_ok=True)
        tr2.write_text(
            json.dumps({"step_index": 0, "created_at": iso_other, "content": f"[main {c3_hash}] agy matched by commit hash"})
            + "\n",
            encoding="utf-8",
        )

        os.environ["CODESTATS_AGY_BRAIN"] = str(brain_root)
        agy_res = load_commits(agy_repo)
        ac = agy_res["commits"]
        eq("gitlog agy helpers", [c["helper"] for c in ac], ["", "Antigravity", "Antigravity", "Pat"])
        eq("gitlog agy ai flags", [c["ai"] for c in ac], [False, True, True, False])
        # Cached prev built before brain existed is enriched on warm load too
        eq("gitlog agy enriches cached prev", load_commits(agy_repo, prev={"v": 1, "head": agy_res["head"], "commits": pre_commits}), agy_res)
    finally:
        if old_brain is None:
            os.environ.pop("CODESTATS_AGY_BRAIN", None)
        else:
            os.environ["CODESTATS_AGY_BRAIN"] = old_brain
