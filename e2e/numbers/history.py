"""Known-numbers check for codestats.analyzers.history (CONTRACTS 6.1, R0b, R8, R42-R51).

Expected values follow the commit history counting rules:
- W08-6: added, removed, and nfiles sum every entry in commit["files"] (including non-code,
  deleted, and binary files; merge commits with files=[] contribute 0, 0, 0).
- W08-7: empty commit list yields totals {"commits": 0, "ai_commits": 0, "first_ts": None, "last_ts": None}.
- W08-8: helpers omits "", includes all non-empty co-authors (AI and human), sorts by (-commits, helper);
  people sorts by (-commits, author); both are uncapped.
- W08-9: days and ai_days cover all commits in ctx.commits as sparse local-time YYYY-MM-DD dicts.
- W08-10: recent takes reversed(ctx.commits)[:500]; first_ts/last_ts use min/max of ts.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from make_fixture import commit, new_repo, py, run_git, write


def _set_author(repo: Path, name: str) -> None:
    run_git(repo, "config", "user.name", name)


def run(eq, tmp: Path) -> None:
    from codestats.analyzers import history
    from codestats.context import ScanContext
    from codestats.gitlog import load_commits
    from codestats.scanner import scan

    eq("history NAME", history.NAME, "history")
    eq("history VERSION", history.VERSION, 1)

    # ---- 1. Real git fixture with multiple authors, AI & human helpers, binary/non-code/deleted/merge
    repo = new_repo(tmp / "repo")

    t1 = datetime(2025, 6, 10, 10, 0, 0)
    t2 = datetime(2025, 6, 10, 11, 0, 0)
    t3 = datetime(2025, 6, 11, 12, 0, 0)
    t4 = datetime(2025, 6, 11, 12, 0, 0)  # exact same second as t3
    t5 = datetime(2025, 6, 12, 9, 0, 0)
    t6 = datetime(2025, 6, 12, 8, 0, 0)   # side branch commit
    t7 = datetime(2025, 6, 13, 15, 0, 0)  # merge commit on a day with 0 AI commits

    # c1: Alice, no helper; src/app.py (+6) + README.md (+3 non-code) => +9, -0, nfiles=2
    _set_author(repo, "Alice")
    write(repo / "src" / "app.py", py(5, ["hdr"], 0))
    write(repo / "README.md", "line 1\nline 2\nline 3\n")
    commit(repo, "c1 initial", when=t1)

    # c2: Bob, AI helper; src/app.py (+4) + data/blob.bin (binary 0,0) => +4, -0, nfiles=2
    _set_author(repo, "Bob")
    write(repo / "src" / "app.py", py(9, ["hdr"], 0))
    write(repo / "data" / "blob.bin", b"\x00\x01\x02\x03" * 64)
    commit(
        repo,
        "c2 bob ai\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>",
        when=t2,
    )

    # c3: Bob, human helper; src/app.py (-2) => +0, -2, nfiles=1
    _set_author(repo, "Bob")
    write(repo / "src" / "app.py", py(7, ["hdr"], 0))
    commit(
        repo,
        "c3 bob human\n\nCo-Authored-By: Pat <pat@example.invalid>",
        when=t3,
    )

    # c4: Alice, AI helper, same second as c3; delete README.md (-3) + add src/extra.py (+4) => +4, -3, nfiles=2
    _set_author(repo, "Alice")
    (repo / "README.md").unlink()
    write(repo / "src" / "extra.py", py(4, [], 0))
    commit(
        repo,
        "c4 alice ai\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>",
        when=t4,
    )

    # c5: Cara, AI helper; src/extra.py (+2) => +2, -0, nfiles=1
    _set_author(repo, "Cara")
    write(repo / "src" / "extra.py", py(6, [], 0))
    commit(
        repo,
        "c5 cara ai\n\nCo-Authored-By: Gemini Pro <gemini@example.invalid>",
        when=t5,
    )

    # c6: Cara on side branch from first commit; src/side.py (+3) => +3, -0, nfiles=1
    c1_hash = load_commits(repo)["commits"][0]["h"]
    run_git(repo, "checkout", "-q", "-b", "side", c1_hash)
    _set_author(repo, "Cara")
    write(repo / "src" / "side.py", py(3, [], 0))
    commit(repo, "c6 side", when=t6)

    # c7: Alice merges side (--no-ff); merge commit has files=[] => +0, -0, nfiles=0
    run_git(repo, "checkout", "-q", "main")
    _set_author(repo, "Alice")
    run_git(repo, "merge", "-q", "--no-ff", "side", "-m", "c7 merge side", when=t7)

    core = scan(repo)
    commits = load_commits(repo)["commits"]
    ctx = ScanContext(repo, core, commits)
    res = history.analyze(ctx)

    eq("history days", res["days"], {
        "2025-06-10": 2,
        "2025-06-11": 2,
        "2025-06-12": 2,
        "2025-06-13": 1,
    })
    # 2025-06-13 has 0 AI commits and must be omitted (sparse)
    eq("history ai_days", res["ai_days"], {
        "2025-06-10": 1,
        "2025-06-11": 1,
        "2025-06-12": 1,
    })
    # Alice: 3 commits (1 AI), +13 -3; Bob & Cara tie at 2 commits => alphabetical tie-break
    eq("history people", res["people"], [
        ["Alice", 3, 1, 13, 3],
        ["Bob", 2, 1, 4, 2],
        ["Cara", 2, 1, 5, 0],
    ])
    # Empty helper omitted; human "Pat" included; Gemini Pro & Pat tie at 1 => alphabetical
    eq("history helpers", res["helpers"], [
        ["Claude Opus 5.5", 2],
        ["Gemini Pro", 1],
        ["Pat", 1],
    ])
    eq("history totals", res["totals"], {
        "commits": 7,
        "ai_commits": 3,
        "first_ts": int(t1.timestamp()),
        "last_ts": int(t7.timestamp()),
    })

    recent = res["recent"]
    eq("history recent count", len(recent), 7)
    expected_keys = {"h", "ts", "author", "helper", "ai", "subject", "added", "removed", "nfiles"}
    eq("history recent item keys", bool(recent) and all(set(r.keys()) == expected_keys for r in recent), True)
    eq("history recent matches reversed ctx.commits order", [r["h"] for r in recent], [c["h"] for c in reversed(commits)])
    eq("history recent first is merge", (recent[0]["subject"], recent[0]["added"], recent[0]["removed"], recent[0]["nfiles"]),
       ("c7 merge side", 0, 0, 0))
    eq("history recent last is c1", (recent[-1]["subject"], recent[-1]["added"], recent[-1]["removed"], recent[-1]["nfiles"]),
       ("c1 initial", 9, 0, 2))
    by_subj = {r["subject"]: r for r in recent}
    eq("history recent c2 binary counts in nfiles", (by_subj["c2 bob ai"]["added"], by_subj["c2 bob ai"]["removed"], by_subj["c2 bob ai"]["nfiles"]), (4, 0, 2))
    eq("history recent c4 deleted file counts", (by_subj["c4 alice ai"]["added"], by_subj["c4 alice ai"]["removed"], by_subj["c4 alice ai"]["nfiles"]), (4, 3, 2))
    # Same-second commits c4 (newer) and c3 (older): c4 must precede c3 in recent
    idx_c4 = next(i for i, r in enumerate(recent) if r["subject"] == "c4 alice ai")
    idx_c3 = next(i for i, r in enumerate(recent) if r["subject"] == "c3 bob human")
    eq("history recent preserves same-second order", idx_c4 < idx_c3, True)

    # ---- 2. Non-git folder (empty commits)
    plain = tmp / "plain"
    write(plain / "main.py", py(5, [], 0))
    plain_core = scan(plain)
    plain_ctx = ScanContext(plain, plain_core, load_commits(plain)["commits"])
    eq("history empty repo", history.analyze(plain_ctx), {
        "days": {},
        "ai_days": {},
        "people": [],
        "helpers": [],
        "recent": [],
        "totals": {"commits": 0, "ai_commits": 0, "first_ts": None, "last_ts": None},
    })

    # ---- 3. 500-commit cap on recent, skewed timestamps min/max for first_ts/last_ts, order preservation
    base_ts = int(datetime(2025, 6, 1, 12, 0, 0).timestamp())
    synth = []
    for i in range(505):
        if i == 0:
            ts = base_ts + 100  # skewed forward relative to commit 1
        elif i == 1:
            ts = base_ts + 50   # true minimum ts
        elif i == 502:
            ts = base_ts + 99999  # true maximum ts (not at the tail)
        elif i in (503, 504):
            ts = base_ts + 50000  # shared timestamp on last two commits
        else:
            ts = base_ts + 1000 + i
        synth.append({
            "h": f"h{i:03d}",
            "ts": ts,
            "author": "Dev",
            "helper": "",
            "ai": False,
            "subject": f"commit {i}",
            "files": [[1, 0, "a.py"]],
            "renames": [],
        })
    synth_ctx = ScanContext(plain, plain_core, synth)
    synth_res = history.analyze(synth_ctx)
    eq("history recent cap 500", len(synth_res["recent"]), 500)
    eq("history recent cap head", [synth_res["recent"][0]["h"], synth_res["recent"][1]["h"]], ["h504", "h503"])
    eq("history recent cap tail", synth_res["recent"][-1]["h"], "h005")
    eq("history skewed totals", synth_res["totals"], {
        "commits": 505,
        "ai_commits": 0,
        "first_ts": base_ts + 50,
        "last_ts": base_ts + 99999,
    })
