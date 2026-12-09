"""Known-numbers checks for codestats.analyzers.sessions (CONTRACTS 6.9, R8, R38, W16).

Expected values follow the approved W16 / R38 rules:
- Folder encoding: non-[A-Za-z0-9] characters in str(Path(root)) replaced by '-'.
- Folder match: exact encoded name ("main") or encoded + "--claude-worktrees-<name>" (where=<name>),
  case-insensitive on Windows. Empty CODESTATS_CLAUDE_PROJECTS="" disables lookup.
- Direct *.jsonl files only (subdirectories and non-.jsonl files ignored).
- first_ts: epoch float of first valid top-level timestamp or snapshot.timestamp in first 64 KB, else None.
- title: customTitle of last JSON line with type == "custom-title" within last 16 MB, stripped & capped at 200 chars.
- Ordering: last_ts descending, tie-break (where, id) ascending; sessions capped at 100, count = total found.
- Cache: cache/<cid>/perfile-sessions.json keyed by full file path, pruning deleted files.
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from codestats import store
from codestats.analyzers import sessions as sessions_mod
from codestats.context import ScanContext

_TAIL_BYTES = 16 * 1024 * 1024


def _enc(root: Path) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", str(Path(root)))


def _write_jsonl(path: Path, lines: list[str], mtime: float) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = ("\n".join(lines) + "\n").encode("utf-8")
    path.write_bytes(data)
    os.utime(path, (mtime, mtime))
    return len(data)


def _ctx_for(root: Path) -> ScanContext:
    cid = store.codebase_id(str(root))
    core = {"id": cid, "root": str(root), "name": root.name, "files": []}
    return ScanContext(root=root, core=core, commits=[], cid=cid)


def run(eq, tmp: Path) -> None:
    saved_env = dict(os.environ)
    try:
        data_root = tmp / "data"
        projects = tmp / "projects"
        projects.mkdir(parents=True, exist_ok=True)
        os.environ["CODESTATS_DATA"] = str(data_root)
        os.environ["CODESTATS_CLAUDE_PROJECTS"] = str(projects)

        # ---- 1. Folder matching, Windows case-insensitivity, worktrees, non-matches
        eq("sessions enc C:\\Projects\\Demo", sessions_mod.enc("C:\\Projects\\Demo"), "C--Projects-Demo")
        repo = (tmp / "My Repo_1").resolve()
        repo.mkdir(parents=True, exist_ok=True)
        encoded = _enc(repo)
        # On Windows flip drive-letter case to verify case-insensitive matching (R38 / W16-11).
        main_folder_name = (
            encoded[0].swapcase() + encoded[1:]
            if sys.platform == "win32" and encoded and encoded[0].isalpha()
            else encoded
        )
        main_dir = projects / main_folder_name
        wt_dir = projects / f"{encoded}--claude-worktrees-feat-auth"
        unrelated_1 = projects / f"{encoded}-other"
        unrelated_2 = projects / f"{encoded}--other"

        t_base = 1_780_000_000.0
        ts_s1_first = datetime(2026, 6, 1, 10, 0, 0, tzinfo=timezone.utc).timestamp()
        ts_s2_first = datetime(2026, 6, 2, 12, 30, 0, tzinfo=timezone.utc).timestamp()

        s1_bytes = _write_jsonl(
            main_dir / "s1.jsonl",
            [
                json.dumps(
                    {
                        "type": "file-history-snapshot",
                        "snapshot": {"timestamp": "2026-06-01T10:00:00Z"},
                    },
                    separators=(",", ":"),
                ),
                json.dumps({"type": "user", "timestamp": "2026-06-01T10:05:00Z"}, separators=(",", ":")),
                json.dumps({"type": "custom-title", "customTitle": "First title"}, separators=(",", ":")),
                json.dumps({"type": "custom-title", "customTitle": "  Second title  "}),  # spaced JSON
            ],
            t_base + 100.0,
        )
        s2_bytes = _write_jsonl(
            wt_dir / "s2.jsonl",
            [
                json.dumps({"type": "user", "timestamp": "2026-06-02T12:30:00+00:00"}),
                json.dumps({"type": "custom-title", "customTitle": "A" * 250}),
            ],
            t_base + 200.0,
        )
        s3_bytes = _write_jsonl(
            main_dir / "s3.jsonl",
            [
                "not valid json",
                json.dumps({"type": "summary", "text": "no timestamp or title"}),
            ],
            t_base + 100.0,  # same mtime as s1 to verify deterministic tie-break
        )
        # Nested jsonl and non-jsonl files must be ignored.
        _write_jsonl(main_dir / "sub" / "nested.jsonl", ['{"type":"user","timestamp":"2026-06-01T00:00:00Z"}'], t_base + 300.0)
        (main_dir / "notes.txt").write_text("ignore me", encoding="utf-8")
        _write_jsonl(unrelated_1 / "u1.jsonl", ['{"type":"user"}'], t_base + 400.0)
        _write_jsonl(unrelated_2 / "u2.jsonl", ['{"type":"user"}'], t_base + 400.0)

        found = sessions_mod.iter_session_files(repo)
        eq("sessions iter_session_files count", len(found), 3)
        eq(
            "sessions iter_session_files (where, stem)",
            sorted((w, p.stem) for w, p in found),
            [("feat-auth", "s2"), ("main", "s1"), ("main", "s3")],
        )

        ctx = _ctx_for(repo)
        res = sessions_mod.analyze(ctx)
        eq("sessions count", res.get("count"), 3)
        items = res.get("sessions", [])
        eq("sessions ids ordered", [s["id"] for s in items], ["s2", "s1", "s3"])
        eq("sessions s2 where", items[0]["where"] if len(items) > 0 else None, "feat-auth")
        eq("sessions s2 title capped 200", items[0]["title"] if len(items) > 0 else None, "A" * 200)
        eq("sessions s2 first_ts", items[0]["first_ts"] if len(items) > 0 else None, ts_s2_first)
        eq("sessions s2 bytes", items[0]["bytes"] if len(items) > 0 else None, s2_bytes)
        eq("sessions s1 where", items[1]["where"] if len(items) > 1 else None, "main")
        eq("sessions s1 title last wins", items[1]["title"] if len(items) > 1 else None, "Second title")
        eq("sessions s1 first_ts snapshot", items[1]["first_ts"] if len(items) > 1 else None, ts_s1_first)
        eq("sessions s1 bytes", items[1]["bytes"] if len(items) > 1 else None, s1_bytes)
        eq("sessions s3 title empty", items[2]["title"] if len(items) > 2 else None, "")
        eq("sessions s3 first_ts None", items[2]["first_ts"] if len(items) > 2 else "missing", None)
        eq("sessions s3 bytes", items[2]["bytes"] if len(items) > 2 else None, s3_bytes)

        # ---- 2. Cache write, hit, update, and pruning
        cache_doc = store.load_json(ctx.cid, "perfile-sessions")
        eq("sessions cache saved v=1", isinstance(cache_doc, dict) and cache_doc.get("v") == 1, True)
        eq("sessions cache entry count", len((cache_doc or {}).get("files", {})), 3)

        # Second run with unchanged files returns identical result with zero file re-reads.
        orig_inspect = sessions_mod._inspect_session
        inspect_calls = [0]

        def _counting_inspect(path: Path, size: int):
            inspect_calls[0] += 1
            return orig_inspect(path, size)

        sessions_mod._inspect_session = _counting_inspect
        try:
            res2 = sessions_mod.analyze(ctx)
        finally:
            sessions_mod._inspect_session = orig_inspect
        eq("sessions cached run equals first", res2, res)
        eq("sessions cached run zero file reads", inspect_calls[0], 0)

        # Modify s3 -> new title picked up; delete s3 -> pruned from cache.
        _write_jsonl(
            main_dir / "s3.jsonl",
            [json.dumps({"type": "custom-title", "customTitle": "Renamed s3"})],
            t_base + 250.0,
        )
        res3 = sessions_mod.analyze(ctx)
        eq("sessions updated s3 is newest", res3["sessions"][0]["id"] if res3["sessions"] else None, "s3")
        eq("sessions updated s3 title", res3["sessions"][0]["title"] if res3["sessions"] else None, "Renamed s3")

        (main_dir / "s3.jsonl").unlink()
        res4 = sessions_mod.analyze(ctx)
        eq("sessions after delete count", res4["count"], 2)
        cache_doc2 = store.load_json(ctx.cid, "perfile-sessions")
        eq("sessions cache pruned deleted file", len((cache_doc2 or {}).get("files", {})), 2)

        # ---- 3. 16 MB tail limit & 64 KB head limit
        repo_big = (tmp / "repo-big").resolve()
        repo_big.mkdir(parents=True, exist_ok=True)
        big_dir = projects / _enc(repo_big)
        big_dir.mkdir(parents=True, exist_ok=True)
        big_file = big_dir / "big.jsonl"
        ts_big = datetime(2026, 5, 1, 0, 0, 0, tzinfo=timezone.utc).timestamp()
        head_lines = (
            b'{"type":"user","timestamp":"2026-05-01T00:00:00Z"}\n'
            b'{"type":"custom-title","customTitle":"Too early"}\n'
        )
        pad_line = b'{"type":"assistant","pad":"' + (b"x" * 1000) + b'"}\n'
        pad_count = (_TAIL_BYTES // len(pad_line)) + 50
        with big_file.open("wb") as fh:
            fh.write(head_lines)
            for _ in range(pad_count):
                fh.write(pad_line)
        os.utime(big_file, (t_base + 500.0, t_base + 500.0))

        ctx_big = _ctx_for(repo_big)
        res_big1 = sessions_mod.analyze(ctx_big)
        big_item1 = res_big1["sessions"][0] if res_big1["sessions"] else {}
        eq("sessions >16MB first_ts from head", big_item1.get("first_ts"), ts_big)
        eq("sessions >16MB ignores title before tail", big_item1.get("title"), "")

        with big_file.open("ab") as fh:
            fh.write(b'{"type":"custom-title","customTitle":"Near end"}\n')
        os.utime(big_file, (t_base + 510.0, t_base + 510.0))
        res_big2 = sessions_mod.analyze(ctx_big)
        big_item2 = res_big2["sessions"][0] if res_big2["sessions"] else {}
        eq("sessions >16MB finds title in tail", big_item2.get("title"), "Near end")

        # 64 KB head limit: timestamp only after 64 KB yields first_ts == None.
        late_file = big_dir / "late_ts.jsonl"
        pad_64k = b'{"type":"assistant","pad":"' + (b"y" * 1000) + b'"}\n'
        with late_file.open("wb") as fh:
            for _ in range(70):
                fh.write(pad_64k)
            fh.write(b'{"type":"user","timestamp":"2026-05-02T00:00:00Z"}\n')
        os.utime(late_file, (t_base + 520.0, t_base + 520.0))
        res_big3 = sessions_mod.analyze(ctx_big)
        late_item = next((s for s in res_big3["sessions"] if s["id"] == "late_ts"), {})
        eq("sessions >64KB timestamp ignored", late_item.get("first_ts", "missing"), None)

        # ---- 4. 100-session cap and total count
        repo_many = (tmp / "repo-many").resolve()
        repo_many.mkdir(parents=True, exist_ok=True)
        many_dir = projects / _enc(repo_many)
        for i in range(105):
            _write_jsonl(
                many_dir / f"s{i:03d}.jsonl",
                [json.dumps({"type": "user", "timestamp": "2026-06-01T00:00:00Z"})],
                t_base + i,
            )
        ctx_many = _ctx_for(repo_many)
        res_many = sessions_mod.analyze(ctx_many)
        eq("sessions cap total count", res_many.get("count"), 105)
        eq("sessions cap len == 100", len(res_many.get("sessions", [])), 100)
        eq("sessions cap newest id", res_many["sessions"][0]["id"] if res_many["sessions"] else None, "s104")
        eq("sessions cap 100th id", res_many["sessions"][-1]["id"] if res_many["sessions"] else None, "s005")

        # ---- 5. Empty CODESTATS_CLAUDE_PROJECTS="" and missing folder (R38)
        os.environ["CODESTATS_CLAUDE_PROJECTS"] = ""
        eq("sessions empty env iter_session_files", sessions_mod.iter_session_files(repo), [])
        eq("sessions empty env analyze", sessions_mod.analyze(ctx), {"sessions": [], "count": 0})

        os.environ["CODESTATS_CLAUDE_PROJECTS"] = str(tmp / "does-not-exist")
        eq("sessions missing dir iter_session_files", sessions_mod.iter_session_files(repo), [])
        eq("sessions missing dir analyze", sessions_mod.analyze(ctx), {"sessions": [], "count": 0})
    finally:
        for k in list(os.environ.keys()):
            if k not in saved_env:
                del os.environ[k]
        os.environ.update(saved_env)
