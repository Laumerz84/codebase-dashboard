"""Known-numbers and contract tests for codestats.brief (CONTRACTS 8, R37, R38, W18-12..W18-15).

Runs against e2e\\fake_agy.py (never real agy). Checks:
- about and week generation, prompt format, 24k prompt cap, 4k CLAUDE.md/AGENTS.md caps,
  week 40-commit / 10-file caps, CLI flags (no --dangerously-skip-permissions)
- secret redaction (planted secrets never appear in calls.jsonl; [removed] does)
- oversize answer capping (C 8 + W18-15 defaults) and unknown key stripping
- garbage and status=ERROR answers return ok=False without clobbering saved briefings
- settings.briefs off/button/auto handling (including W18-12 generate refusal when off)
- card.json one_liner patch on about generation (W18-13)
- reset_auto() 20h cooldown and maybe_auto() 5-about / 10-week limits, 20-commit / rebase /
  non-git rules (W18-14), and 24h week staleness rule
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

from make_fixture import commit, new_repo, py, write

from codestats import brief, gitlog, scanner, settings, store
from codestats.context import ScanContext


def _read_calls(agy_dir: Path) -> list[dict]:
    p = agy_dir / "calls.jsonl"
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def _seed_scanned_repo(
    root: Path,
    *,
    commits_override: list[dict] | None = None,
    head_override: str | None = None,
    flags: list | None = None,
    tangle_fns: list | None = None,
) -> tuple[str, dict, dict, ScanContext]:
    root = root.resolve()
    core = scanner.scan(root)
    cid = core["id"]
    store.save_json(cid, "core", core)
    if commits_override is not None:
        head = head_override if head_override is not None else (commits_override[-1]["h"] if commits_override else "")
        commits_doc = {"v": 1, "head": head, "commits": commits_override}
    else:
        commits_doc = gitlog.load_commits(root)
    store.save_json(cid, "commits", commits_doc)
    card = {
        "cid": cid,
        "name": root.name,
        "root": str(root),
        "scanned_ts": core["scanned_ts"],
        "is_git": core["is_git"],
        "flags": flags if flags is not None else [],
        "one_liner": "",
    }
    store.save_json(cid, "card", card)
    if tangle_fns is not None:
        store.save_json(
            cid,
            "tangle",
            {
                "v": 1,
                "at": time.time(),
                "seconds": 0.01,
                "ok": True,
                "error": None,
                "data": {"functions": tangle_fns, "files": {}, "totals": {}},
            },
        )
    ctx = ScanContext(root, core, commits_doc["commits"], cid=cid, now=time.time())
    return cid, core, commits_doc, ctx


def run(eq, tmp: Path) -> None:
    agy_dir = Path(os.environ["FAKE_AGY_DIR"])
    now_dt = datetime.now().replace(microsecond=0)

    # Planted fake secrets (constructed so literal patterns are tested without printing values)
    secret_aws = "AKIA" + "1234567890ABCDEF"
    secret_pwd = "superSecretValue98765"
    secret_gh = "ghp_" + "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"

    # ---- Fixture 1: git repo with secrets in README + commit subject, long CLAUDE.md/AGENTS.md
    repo1 = new_repo(tmp / "repo1")
    write(
        repo1 / "README.md",
        "Repo1 README header\n"
        f"aws_key = {secret_aws}\n"
        f'password = "{secret_pwd}"\n'
        "Clean documentation line\n",
    )
    write(repo1 / "CLAUDE.md", "CLAUDE_START " + ("c" * 3980) + " CLAUDE_BEYOND_4K\n")
    write(repo1 / "AGENTS.md", "AGENTS_START " + ("a" * 3980) + " AGENTS_BEYOND_4K\n")
    write(repo1 / "src" / "app.py", py(20, ["main module"], 2))
    write(repo1 / "requirements.txt", "flask>=3\nrequests\n")
    commit(repo1, "initial setup", when=now_dt - timedelta(days=3))
    write(repo1 / "src" / "app.py", py(25, ["updated"], 2))
    commit(repo1, f"add token {secret_gh}", when=now_dt - timedelta(days=1))

    cid1, _core1, commits1, ctx1 = _seed_scanned_repo(
        repo1,
        flags=[["uncommitted", 1, time.time() - 60]],
        tangle_fns=[["src/app.py", "big_fn", 1, 30, 12, True]],
    )

    # 1. Normal about briefing
    res_about = brief.generate(cid1, "about")
    eq("brief about ok", res_about.get("ok"), True)
    eq("brief about error None", res_about.get("error"), None)
    loaded1 = brief.load(cid1)
    eq("brief load about head full hash", (loaded1.get("about") or {}).get("head"), commits1["head"])
    eq("brief load about data matches", (loaded1.get("about") or {}).get("data"), res_about.get("data"))
    eq("brief load week still None", loaded1.get("week"), None)
    card1 = store.load_json(cid1, "card") or {}
    eq("brief about updates card one_liner", card1.get("one_liner"), (res_about.get("data") or {}).get("one_liner"))

    calls = _read_calls(agy_dir)
    eq("brief about recorded 1 agy call", len(calls), 1)
    if calls:
        c0 = calls[-1]
        p0 = c0["prompt"]
        a0 = c0["args"]
        eq("brief about prompt starts with KIND: about", p0.startswith("KIND: about\n"), True)
        eq("brief about prompt <= 24000 chars", len(p0) <= 24000, True)
        eq("brief about prompt redacts AWS key", secret_aws in p0, False)
        eq("brief about prompt redacts password", secret_pwd in p0, False)
        eq("brief about prompt redacts GH token", secret_gh in p0, False)
        eq("brief about prompt has [removed]", "[removed]" in p0, True)
        eq("brief about keeps clean README line", "Clean documentation line" in p0, True)
        eq("brief about keeps CLAUDE.md start", "CLAUDE_START" in p0, True)
        eq("brief about caps CLAUDE.md at 4000", "CLAUDE_BEYOND_4K" in p0, False)
        eq("brief about keeps AGENTS.md start", "AGENTS_START" in p0, True)
        eq("brief about caps AGENTS.md at 4000", "AGENTS_BEYOND_4K" in p0, False)
        eq("brief about includes tangled fn", "big_fn" in p0, True)
        eq("brief about includes dep flask", "flask" in p0, True)
        eq("brief args never include dangerously-skip-permissions", "--dangerously-skip-permissions" in a0, False)
        eq("brief args include --output-format json", "--output-format" in a0 and "json" in a0, True)
        eq("brief args include --json-schema", "--json-schema" in a0, True)
        eq("brief args include --print-timeout 180s", "--print-timeout" in a0 and "180s" in a0, True)

    # 2. Week briefing with 45 commits (cap 40) and 15 files in newest commit (cap 10) + secret
    now_ts = int(time.time())
    many_commits = []
    for i in range(1, 46):
        files = [[1, 0, f"src/f{j:02d}.py"] for j in range(15)] if i == 45 else [[1, 0, "src/app.py"]]
        subj = f"commit-{i:02d} {secret_aws}" if i == 44 else f"commit-{i:02d} work"
        many_commits.append(
            {
                "h": f"{i:07x}",
                "ts": now_ts - (46 - i) * 3600,
                "author": "Dev",
                "helper": "",
                "ai": False,
                "subject": subj,
                "files": files,
                "renames": [],
            }
        )
    repo2 = new_repo(tmp / "repo2")
    write(repo2 / "src" / "app.py", py(10, [], 0))
    commit(repo2, "init", when=now_dt - timedelta(days=2))
    cid2, _, _, _ = _seed_scanned_repo(
        repo2,
        commits_override=many_commits,
        head_override="a" * 40,
        flags=[["unpushed", 2, now_ts - 7200]],
    )
    res_week = brief.generate(cid2, "week")
    eq("brief week ok", res_week.get("ok"), True)
    calls = _read_calls(agy_dir)
    if calls:
        pw = calls[-1]["prompt"]
        eq("brief week prompt starts with KIND: week", pw.startswith("KIND: week\n"), True)
        eq("brief week prompt <= 24000 chars", len(pw) <= 24000, True)
        eq("brief week prompt redacts secret", secret_aws in pw, False)
        eq("brief week prompt has [removed]", "[removed]" in pw, True)
        eq("brief week keeps newest commit-45", "commit-45 work" in pw, True)
        eq("brief week drops commit-05 beyond 40 cap", "commit-05 work" in pw, False)
        eq("brief week keeps file f09 within 10 cap", "src/f09.py" in pw, True)
        eq("brief week drops file f10 beyond 10 cap", "src/f10.py" in pw, False)
        eq("brief week includes loose-end flag", "unpushed" in pw, True)

    # 3. Oversize caps and unknown key dropping
    prev_mode = os.environ.get("FAKE_AGY_MODE")
    try:
        os.environ["FAKE_AGY_MODE"] = "oversize"
        ov_about = brief.generate(cid1, "about")
        eq("brief oversize about ok", ov_about.get("ok"), True)
        ad = ov_about.get("data") or {}
        eq("brief oversize one_liner cap 140", len(ad.get("one_liner", "")), 140)
        eq("brief oversize state cap 200", len(ad.get("state", "")), 200)
        eq("brief oversize what_it_does len 5", len(ad.get("what_it_does", [])), 5)
        eq("brief oversize what_it_does str cap 240", max((len(x) for x in ad.get("what_it_does", [])), default=0), 240)
        eq("brief oversize features len 15", len(ad.get("features", [])), 15)
        eq("brief oversize features name cap 120", max((len(x["name"]) for x in ad.get("features", [])), default=0), 120)
        eq("brief oversize features what cap 240", max((len(x["what"]) for x in ad.get("features", [])), default=0), 240)
        eq("brief oversize how_to_run len 6", len(ad.get("how_to_run", [])), 6)
        eq("brief oversize how_to_run str cap 240", max((len(x) for x in ad.get("how_to_run", [])), default=0), 240)
        eq("brief oversize reusable_parts len 10", len(ad.get("reusable_parts", [])), 10)
        eq("brief oversize parts name cap 120", max((len(x["name"]) for x in ad.get("reusable_parts", [])), default=0), 120)
        eq("brief oversize parts where cap 120", max((len(x["where"]) for x in ad.get("reusable_parts", [])), default=0), 120)
        eq("brief oversize parts what cap 240", max((len(x["what"]) for x in ad.get("reusable_parts", [])), default=0), 240)
        eq("brief oversize about drops unknown key", "extra_unknown_key" in ad, False)

        ov_week = brief.generate(cid1, "week")
        eq("brief oversize week ok", ov_week.get("ok"), True)
        wd = ov_week.get("data") or {}
        eq("brief oversize summary cap 600", len(wd.get("summary", "")), 600)
        eq("brief oversize highlights len 6", len(wd.get("highlights", [])), 6)
        eq("brief oversize highlights str cap 240", max((len(x) for x in wd.get("highlights", [])), default=0), 240)
        eq("brief oversize left_open len 5", len(wd.get("left_open", [])), 5)
        eq("brief oversize left_open str cap 240", max((len(x) for x in wd.get("left_open", [])), default=0), 240)
        eq("brief oversize week drops unknown key", "extra_unknown_key" in wd, False)

        # 4. Garbage and ERROR answers give ok=False and keep previous saved briefing intact
        saved_before = brief.load(cid1)["about"]
        os.environ["FAKE_AGY_MODE"] = "garbage"
        bad_g = brief.generate(cid1, "about")
        eq("brief garbage ok False", bad_g.get("ok"), False)
        eq("brief garbage data None", bad_g.get("data"), None)
        eq("brief garbage preserves previous saved", brief.load(cid1)["about"] == saved_before, True)

        os.environ["FAKE_AGY_MODE"] = "error"
        bad_e = brief.generate(cid1, "week")
        eq("brief status ERROR ok False", bad_e.get("ok"), False)
        eq("brief status ERROR data None", bad_e.get("data"), None)

        # Unscanned cid and unknown kind fail cleanly with 0 agy calls
        os.environ.pop("FAKE_AGY_MODE", None)
        n_before_bad = len(_read_calls(agy_dir))
        eq("brief unknown kind ok False", brief.generate(cid1, "other").get("ok"), False)
        eq("brief unscanned cid ok False", brief.generate("000000000000", "about").get("ok"), False)
        eq("brief invalid calls make 0 agy calls", len(_read_calls(agy_dir)) - n_before_bad, 0)
    finally:
        if prev_mode is None:
            os.environ.pop("FAKE_AGY_MODE", None)
        else:
            os.environ["FAKE_AGY_MODE"] = prev_mode

    # 5. Settings: off and button
    n_before_off = len(_read_calls(agy_dir))
    settings.save({"briefs": "off"})
    off_res = brief.generate(cid1, "about")
    eq("brief off refuses generate", off_res.get("ok"), False)
    brief.maybe_auto(ctx1)
    eq("brief off makes 0 agy calls", len(_read_calls(agy_dir)) - n_before_off, 0)

    settings.save({"briefs": "button"})
    n_before_btn = len(_read_calls(agy_dir))
    brief.maybe_auto(ctx1)
    eq("brief button maybe_auto makes 0 agy calls", len(_read_calls(agy_dir)) - n_before_btn, 0)
    btn_res = brief.generate(cid1, "about")
    eq("brief button allows explicit generate", btn_res.get("ok"), True)

    # 6. maybe_auto limits (5 about, 10 week) + reset_auto 20h cooldown
    # Use a fresh data dir so _auto.json and briefs/ start clean
    auto_data = tmp / "auto_data"
    auto_agy = tmp / "auto_agy"
    saved_data_env = os.environ["CODESTATS_DATA"]
    saved_agy_env = os.environ["FAKE_AGY_DIR"]
    try:
        os.environ["CODESTATS_DATA"] = str(auto_data)
        os.environ["FAKE_AGY_DIR"] = str(auto_agy)
        settings.save({"briefs": "auto"})

        ctxs = []
        for idx in range(12):
            r = tmp / "auto_repos" / f"p{idx:02d}"
            write(r / "main.py", py(5, [], 0))
            cmts = [
                {
                    "h": f"{idx:02x}00001",
                    "ts": now_ts - 3600,
                    "author": "Dev",
                    "helper": "",
                    "ai": False,
                    "subject": f"recent work {idx}",
                    "files": [[5, 0, "main.py"]],
                    "renames": [],
                }
            ]
            cid_i, core_i, _, ctx_i = _seed_scanned_repo(
                r,
                commits_override=cmts,
                head_override=f"{idx:02x}00001" + "0" * 33,
            )
            # Mark is_git True in core so git-head rules apply
            core_i["is_git"] = True
            store.save_json(cid_i, "core", core_i)
            ctxs.append((cid_i, ctx_i))

        eq("brief reset_auto first run True", brief.reset_auto(), True)
        for _, ctx_i in ctxs:
            brief.maybe_auto(ctx_i)

        auto_calls = _read_calls(auto_agy)
        about_calls = [c for c in auto_calls if c["prompt"].startswith("KIND: about\n")]
        week_calls = [c for c in auto_calls if c["prompt"].startswith("KIND: week\n")]
        eq("brief maybe_auto caps about at 5", len(about_calls), 5)
        eq("brief maybe_auto caps week at 10", len(week_calls), 10)

        # Second reset_auto within 20 hours returns False and blocks further calls
        eq("brief reset_auto within 20h False", brief.reset_auto(), False)
        before_blocked = len(_read_calls(auto_agy))
        for _, ctx_i in ctxs[5:]:
            brief.maybe_auto(ctx_i)
        eq("brief maybe_auto after cooldown makes 0 calls", len(_read_calls(auto_agy)) - before_blocked, 0)

        # Backdate _auto.json > 20h -> reset_auto returns True again
        auto_meta = auto_data / "briefs" / "_auto.json"
        eq("brief _auto.json exists", auto_meta.is_file(), True)
        auto_meta.write_text(json.dumps({"last_started": time.time() - 21 * 3600}), encoding="utf-8")
        eq("brief reset_auto after 20h True", brief.reset_auto(), True)

        # Test 20-commit threshold, rebased head, non-git, and 24h week staleness
        def _make_seq_commits(n: int, prefix: str, recent: bool = True) -> list[dict]:
            base_ts = now_ts - 3600 if recent else now_ts - 20 * 86400
            return [
                {
                    "h": f"{prefix}{i:05x}",
                    "ts": base_ts - (n - i) * 60,
                    "author": "Dev",
                    "helper": "",
                    "ai": False,
                    "subject": f"c{i}",
                    "files": [[1, 0, "main.py"]],
                    "renames": [],
                }
                for i in range(n)
            ]

        # (a) 19 commits since saved head -> no about refresh; fresh week (2h old) -> no week refresh
        r19 = tmp / "auto_repos" / "c19"
        write(r19 / "main.py", py(5, [], 0))
        cmts19 = _make_seq_commits(20, "aa")
        cid19, core19, _, ctx19 = _seed_scanned_repo(r19, commits_override=cmts19, head_override=cmts19[-1]["h"] + "0" * 33)
        core19["is_git"] = True
        store.save_json(cid19, "core", core19)
        (auto_data / "briefs" / f"{cid19}.json").write_text(
            json.dumps(
                {
                    "about": {"at": now_ts - 7200, "head": cmts19[0]["h"] + "0" * 33, "data": {"one_liner": "old"}},
                    "week": {"at": now_ts - 7200, "head": cmts19[-1]["h"] + "0" * 33, "data": {"summary": "fresh"}},
                }
            ),
            encoding="utf-8",
        )
        before_19 = len(_read_calls(auto_agy))
        brief.maybe_auto(ctx19)
        eq("brief 19 commits + fresh week makes 0 calls", len(_read_calls(auto_agy)) - before_19, 0)

        # (b) 20 commits since saved head + 25h-old week -> both about and week refresh
        r20 = tmp / "auto_repos" / "c20"
        write(r20 / "main.py", py(5, [], 0))
        cmts20 = _make_seq_commits(21, "bb")
        cid20, core20, _, ctx20 = _seed_scanned_repo(r20, commits_override=cmts20, head_override=cmts20[-1]["h"] + "0" * 33)
        core20["is_git"] = True
        store.save_json(cid20, "core", core20)
        (auto_data / "briefs" / f"{cid20}.json").write_text(
            json.dumps(
                {
                    "about": {"at": now_ts - 90000, "head": cmts20[0]["h"] + "0" * 33, "data": {"one_liner": "old"}},
                    "week": {"at": now_ts - 25 * 3600, "head": cmts20[-1]["h"] + "0" * 33, "data": {"summary": "stale"}},
                }
            ),
            encoding="utf-8",
        )
        before_20 = len(_read_calls(auto_agy))
        brief.maybe_auto(ctx20)
        new_20 = _read_calls(auto_agy)[before_20:]
        eq("brief 20 commits + stale week makes 2 calls", len(new_20), 2)

        # (c) Rebased/missing head -> refreshes about; no commits in 7d -> skips week
        r_reb = tmp / "auto_repos" / "rebased"
        write(r_reb / "main.py", py(5, [], 0))
        cmts_old = _make_seq_commits(3, "cc", recent=False)
        cid_reb, core_reb, _, ctx_reb = _seed_scanned_repo(
            r_reb, commits_override=cmts_old, head_override=cmts_old[-1]["h"] + "0" * 33
        )
        core_reb["is_git"] = True
        store.save_json(cid_reb, "core", core_reb)
        (auto_data / "briefs" / f"{cid_reb}.json").write_text(
            json.dumps({"about": {"at": now_ts - 90000, "head": "f" * 40, "data": {"one_liner": "old"}}, "week": None}),
            encoding="utf-8",
        )
        before_reb = len(_read_calls(auto_agy))
        brief.maybe_auto(ctx_reb)
        new_reb = _read_calls(auto_agy)[before_reb:]
        eq("brief rebased head refreshes about only", [c["prompt"].splitlines()[0] for c in new_reb], ["KIND: about"])

        # (d) Non-git codebase with existing about -> never auto-refreshes
        r_ng = tmp / "auto_repos" / "nongit"
        write(r_ng / "main.py", py(5, [], 0))
        cid_ng, _, _, ctx_ng = _seed_scanned_repo(r_ng, commits_override=[], head_override="")
        (auto_data / "briefs" / f"{cid_ng}.json").write_text(
            json.dumps({"about": {"at": now_ts - 90000, "head": "", "data": {"one_liner": "kept"}}, "week": None}),
            encoding="utf-8",
        )
        before_ng = len(_read_calls(auto_agy))
        brief.maybe_auto(ctx_ng)
        eq("brief non-git with existing about makes 0 calls", len(_read_calls(auto_agy)) - before_ng, 0)
    finally:
        os.environ["CODESTATS_DATA"] = saved_data_env
        os.environ["FAKE_AGY_DIR"] = saved_agy_env
