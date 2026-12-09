"""AI briefings written through the Antigravity CLI (CONTRACTS 8, R37, R38).

Approved rules (R0b, R37, R38, W18-12..W18-15):
- Output envelope: agy prints JSON with "status", "structured_output", and "response".
  "status" other than "SUCCESS" yields ok=False. Take answer from structured_output,
  else result/response/output/text (parsed if str), else first balanced {...} holding
  expected keys. Unknown keys are dropped; invalid types/missing keys yield ok=False.
- Prompt caps (R37): whole prompt <= 24,000 chars (on argv, never stdin); README* <= 6,000;
  CLAUDE.md <= 4,000; AGENTS.md <= 4,000; about uses top-level folders, 40 largest source
  paths, 30 most tangled functions, 20 latest commit subjects, deps; week uses newest 40
  commits in last 7 days with up to 10 files per commit, plus card loose-end flags.
- Secret redaction (C 8, R38): every prompt line matching config.SECRET_PATTERNS is
  replaced by "[removed]" via config.redact_lines() before truncation and sending.
- Answer caps (C 8, W18-15):
  about: one_liner <= 140, state <= 200, what_it_does <= 5 (item <= 240),
         features <= 15 (name <= 120, what <= 240), how_to_run <= 6 (item <= 240),
         reusable_parts <= 10 (name <= 120, where <= 120, what <= 240).
  week:  summary <= 600, highlights <= 6 (item <= 240), left_open <= 5 (item <= 240).
- Refusal when off (W18-12): generate() returns ok=False when settings["briefs"] == "off".
- Card sync (W18-13): successful generate(cid, "about") patches card.json["one_liner"]
  if card.json exists, guarded by a per-cid lock.
- Head tracking & eligibility (W18-14, R37): briefs/<cid>.json stores full commit hash
  from commits.json["head"] ("" for non-git). Non-git generates "about" only when missing;
  git refreshes "about" when missing, >= 20 commits since saved head, or saved head is not
  found in commits (e.g. rebased). "week" auto-generates when commits exist in the last
  7 days and saved "week" is missing or > 24 h old.
- Auto-run throttling (R37): reset_auto() checks briefs/_auto.json (20 h cooldown), resets
  per-run counters (max 5 about, max 10 week attempts per run), and returns bool.
"""
from __future__ import annotations

import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from codestats import config, settings, store

MAX_PROMPT_CHARS = 24_000
README_CAP = 6_000
DOC_CAP = 4_000
ABOUT_MAX_FILES = 40
ABOUT_MAX_TANGLED = 30
ABOUT_MAX_COMMITS = 20
WEEK_MAX_COMMITS = 40
WEEK_MAX_FILES_PER_COMMIT = 10
WEEK_WINDOW_SECONDS = 7 * 86400
AUTO_COOLDOWN_SECONDS = 20 * 3600
AUTO_ABOUT_LIMIT = 5
AUTO_WEEK_LIMIT = 10
AUTO_ABOUT_COMMITS_THRESHOLD = 20
AUTO_WEEK_STALE_SECONDS = 24 * 3600
AGY_TIMEOUT_SECONDS = 200

_NAME_CAP = 120
_WHERE_CAP = 120
_ITEM_CAP = 240

_ABOUT_KEYS = frozenset({"one_liner", "what_it_does", "features", "how_to_run", "reusable_parts", "state"})
_WEEK_KEYS = frozenset({"summary", "highlights", "left_open"})
_ENVELOPE_FIELDS = ("structured_output", "result", "response", "output", "text")

_ABOUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["one_liner", "what_it_does", "features", "how_to_run", "reusable_parts", "state"],
    "properties": {
        "one_liner": {"type": "string", "maxLength": 140},
        "what_it_does": {
            "type": "array",
            "maxItems": 5,
            "items": {"type": "string", "maxLength": _ITEM_CAP},
        },
        "features": {
            "type": "array",
            "maxItems": 15,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "what"],
                "properties": {
                    "name": {"type": "string", "maxLength": _NAME_CAP},
                    "what": {"type": "string", "maxLength": _ITEM_CAP},
                },
            },
        },
        "how_to_run": {
            "type": "array",
            "maxItems": 6,
            "items": {"type": "string", "maxLength": _ITEM_CAP},
        },
        "reusable_parts": {
            "type": "array",
            "maxItems": 10,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "where", "what"],
                "properties": {
                    "name": {"type": "string", "maxLength": _NAME_CAP},
                    "where": {"type": "string", "maxLength": _WHERE_CAP},
                    "what": {"type": "string", "maxLength": _ITEM_CAP},
                },
            },
        },
        "state": {"type": "string", "maxLength": 200},
    },
}

_WEEK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary", "highlights", "left_open"],
    "properties": {
        "summary": {"type": "string", "maxLength": 600},
        "highlights": {
            "type": "array",
            "maxItems": 6,
            "items": {"type": "string", "maxLength": _ITEM_CAP},
        },
        "left_open": {
            "type": "array",
            "maxItems": 5,
            "items": {"type": "string", "maxLength": _ITEM_CAP},
        },
    },
}

_tmp_seq = itertools.count()
_cid_locks_guard = threading.Lock()
_cid_locks: dict[str, threading.Lock] = {}

_auto_lock = threading.Lock()
_auto_state: dict[str, Any] = {
    "data_dir": None,
    "allowed": False,
    "about": 0,
    "week": 0,
}


def _cid_lock(cid: str) -> threading.Lock:
    with _cid_locks_guard:
        lk = _cid_locks.get(cid)
        if lk is None:
            lk = threading.Lock()
            _cid_locks[cid] = lk
        return lk


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.{next(_tmp_seq)}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        for attempt in range(4):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.01 * (attempt + 1))
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _brief_path(cid: str) -> Path:
    return store.data_dir() / "briefs" / f"{cid}.json"


def _auto_meta_path() -> Path:
    return store.data_dir() / "briefs" / "_auto.json"


def _clean_entry(entry: Any) -> dict[str, Any] | None:
    if not isinstance(entry, dict) or not isinstance(entry.get("data"), dict):
        return None
    at = entry.get("at")
    head = entry.get("head")
    return {
        "at": float(at) if isinstance(at, (int, float)) else 0.0,
        "head": str(head) if isinstance(head, str) else "",
        "data": entry["data"],
    }


def load(cid: str) -> dict[str, dict[str, Any] | None]:
    """Load saved briefings for cid. Returns {"about": {...}|None, "week": {...}|None}."""
    try:
        raw = json.loads(_brief_path(cid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"about": None, "week": None}
    if not isinstance(raw, dict):
        return {"about": None, "week": None}
    return {
        "about": _clean_entry(raw.get("about")),
        "week": _clean_entry(raw.get("week")),
    }


def _read_text_limited(path: Path, max_chars: int) -> str:
    try:
        st = path.stat()
        if not path.is_file() or st.st_size > config.MAX_TEXT:
            return ""
        data = path.read_bytes()
    except OSError:
        return ""
    if len(data) > config.MAX_TEXT or b"\0" in data[:8192]:
        return ""
    text = data.decode("utf-8", errors="replace")
    return config.redact_lines(text)[:max_chars]


def _find_readme(root: Path) -> str:
    if not root.is_dir():
        return ""
    try:
        entries = [p for p in root.iterdir() if p.is_file() and p.name.lower().startswith("readme")]
    except OSError:
        return ""
    if not entries:
        return ""
    priority = {"readme.md": 0, "readme.txt": 1, "readme.rst": 2, "readme": 3}
    entries.sort(key=lambda p: (priority.get(p.name.lower(), 10), p.name.lower()))
    return _read_text_limited(entries[0], README_CAP)


def _find_named_doc(root: Path, lower_name: str) -> str:
    if not root.is_dir():
        return ""
    try:
        for p in root.iterdir():
            if p.is_file() and p.name.lower() == lower_name:
                return _read_text_limited(p, DOC_CAP)
    except OSError:
        return ""
    return ""


def _one_line(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    return " ".join(text.replace("\r", " ").replace("\n", " ").split())


def _build_about_prompt(cid: str, core: dict[str, Any], root: Path, commits_doc: dict[str, Any] | None) -> str:
    parts: list[str] = [
        "KIND: about",
        "",
        (
            "Summarize this codebase in plain English for a developer returning to it after months away. "
            "Use only the facts below and reply with JSON matching the provided schema."
        ),
    ]

    readme = _find_readme(root)
    if readme:
        parts.extend(["", "## README", readme])

    claude_md = _find_named_doc(root, "claude.md")
    if claude_md:
        parts.extend(["", "## CLAUDE.md", claude_md])

    agents_md = _find_named_doc(root, "agents.md")
    if agents_md:
        parts.extend(["", "## AGENTS.md", agents_md])

    # Top-level folders with lines of code
    folders = core.get("folders") if isinstance(core.get("folders"), dict) else {}
    top_folders: list[tuple[int, str, int]] = []
    for fpath, info in folders.items():
        if not isinstance(fpath, str) or not isinstance(info, dict):
            continue
        if fpath == "" or "/" in fpath:
            continue
        code = int(info.get("code") or 0)
        nfiles = int(info.get("files") or 0)
        top_folders.append((code, fpath, nfiles))
    top_folders.sort(key=lambda row: (-row[0], row[1]))
    root_info = folders.get("") if isinstance(folders.get(""), dict) else None
    folder_lines: list[str] = []
    if root_info:
        folder_lines.append(f"(total): {int(root_info.get('code') or 0)} LOC ({int(root_info.get('files') or 0)} files)")
    for code, fpath, nfiles in top_folders[:40]:
        folder_lines.append(f"{fpath}: {code} LOC ({nfiles} files)")
    if folder_lines:
        parts.extend(["", "## Top-level folders", "\n".join(folder_lines)])

    # 40 largest source paths
    files = core.get("files") if isinstance(core.get("files"), list) else []
    src_rows: list[tuple[int, str, str]] = []
    for row in files:
        if isinstance(row, (list, tuple)) and len(row) >= 3 and isinstance(row[0], str):
            src_rows.append((int(row[2] or 0), row[0], str(row[1] or "")))
    src_rows.sort(key=lambda r: (-r[0], r[1]))
    if src_rows:
        lines = [f"{path} ({lang}, {code} LOC)" for code, path, lang in src_rows[:ABOUT_MAX_FILES]]
        parts.extend(["", "## Largest source files", "\n".join(lines)])

    # 30 most tangled function names
    tangle = store.load_analysis(cid, "tangle")
    tangle_fns = tangle.get("functions") if isinstance(tangle, dict) and isinstance(tangle.get("functions"), list) else []
    if tangle_fns:
        t_lines: list[str] = []
        for row in tangle_fns[:ABOUT_MAX_TANGLED]:
            if isinstance(row, (list, tuple)) and len(row) >= 5:
                t_lines.append(f"{row[0]}: {row[1]} (score {row[4]}, {row[3]} lines)")
        if t_lines:
            parts.extend(["", "## Most tangled functions", "\n".join(t_lines)])

    # Last 20 commit subjects
    commits_list = commits_doc.get("commits") if isinstance(commits_doc, dict) and isinstance(commits_doc.get("commits"), list) else []
    if commits_list:
        recent_subjs = [_one_line(c.get("subject")) for c in reversed(commits_list[-ABOUT_MAX_COMMITS:]) if isinstance(c, dict)]
        recent_subjs = [s for s in recent_subjs if s]
        if recent_subjs:
            parts.extend(["", "## Last 20 commit subjects", "\n".join(recent_subjs)])

    # Dependency names
    deps = core.get("deps") if isinstance(core.get("deps"), list) else []
    dep_lines: list[str] = []
    for entry in deps:
        if isinstance(entry, (list, tuple)) and len(entry) >= 3:
            manifest, _count, names = entry[0], entry[1], entry[2]
            if isinstance(names, (list, tuple)) and names:
                dep_lines.append(f"{manifest}: {', '.join(str(n) for n in names[:60])}")
    if dep_lines:
        parts.extend(["", "## Dependencies", "\n".join(dep_lines)])

    return "\n".join(parts)


def _build_week_prompt(cid: str, commits_doc: dict[str, Any] | None, now: float) -> str:
    parts: list[str] = [
        "KIND: week",
        "",
        (
            "Summarize the last 7 days of activity and what is left open in plain English. "
            "Use only the facts below and reply with JSON matching the provided schema."
        ),
    ]

    commits_list = commits_doc.get("commits") if isinstance(commits_doc, dict) and isinstance(commits_doc.get("commits"), list) else []
    cutoff = now - WEEK_WINDOW_SECONDS
    recent = [
        c for c in commits_list
        if isinstance(c, dict) and isinstance(c.get("ts"), (int, float)) and float(c["ts"]) >= cutoff
    ]
    recent.sort(key=lambda c: float(c.get("ts") or 0), reverse=True)
    recent = recent[:WEEK_MAX_COMMITS]

    commit_lines: list[str] = []
    for c in recent:
        ts = float(c.get("ts") or 0)
        when = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
        author = _one_line(c.get("author") or "unknown")
        helper = _one_line(c.get("helper") or "")
        who = f"{author} + {helper}" if helper else author
        subj = _one_line(c.get("subject") or "")
        files_raw = c.get("files") if isinstance(c.get("files"), list) else []
        added = 0
        removed = 0
        fpaths: list[str] = []
        for frow in files_raw:
            if isinstance(frow, (list, tuple)) and len(frow) >= 3:
                added += int(frow[0] or 0)
                removed += int(frow[1] or 0)
                if isinstance(frow[2], str):
                    fpaths.append(frow[2])
        shown = fpaths[:WEEK_MAX_FILES_PER_COMMIT]
        extra = len(fpaths) - len(shown)
        files_str = ", ".join(shown) + (f" (+{extra} more)" if extra > 0 else "")
        commit_lines.append(f"- {when} | {who} | {subj} | +{added} -{removed} | {files_str}")

    parts.extend(["", "## Commits in the last 7 days", "\n".join(commit_lines) if commit_lines else "No commits in the last 7 days."])

    card = store.load_json(cid, "card")
    flags = card.get("flags") if isinstance(card, dict) and isinstance(card.get("flags"), list) else []
    flag_lines: list[str] = []
    for row in flags:
        if isinstance(row, (list, tuple)) and len(row) >= 2:
            fkind, count = row[0], row[1]
            flag_lines.append(f"- {fkind}: {count}")
    parts.extend(["", "## Loose ends", "\n".join(flag_lines) if flag_lines else "None."])

    return "\n".join(parts)


def _finalize_prompt(raw_prompt: str) -> str:
    redacted = config.redact_lines(raw_prompt)
    if len(redacted) > MAX_PROMPT_CHARS:
        return redacted[:MAX_PROMPT_CHARS]
    return redacted


def _validate_about(obj: Any) -> dict[str, Any] | None:
    if not isinstance(obj, dict) or not _ABOUT_KEYS.issubset(obj.keys()):
        return None
    one_liner = obj.get("one_liner")
    what_it_does = obj.get("what_it_does")
    features = obj.get("features")
    how_to_run = obj.get("how_to_run")
    reusable_parts = obj.get("reusable_parts")
    state = obj.get("state")

    if not isinstance(one_liner, str) or not isinstance(state, str):
        return None
    if not isinstance(what_it_does, list) or not all(isinstance(x, str) for x in what_it_does):
        return None
    if not isinstance(how_to_run, list) or not all(isinstance(x, str) for x in how_to_run):
        return None
    if not isinstance(features, list):
        return None
    if not isinstance(reusable_parts, list):
        return None

    clean_features: list[dict[str, str]] = []
    for item in features[:15]:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not isinstance(item.get("what"), str):
            return None
        clean_features.append({"name": item["name"][:_NAME_CAP], "what": item["what"][:_ITEM_CAP]})

    clean_parts: list[dict[str, str]] = []
    for item in reusable_parts[:10]:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("name"), str)
            or not isinstance(item.get("where"), str)
            or not isinstance(item.get("what"), str)
        ):
            return None
        clean_parts.append(
            {
                "name": item["name"][:_NAME_CAP],
                "where": item["where"][:_WHERE_CAP],
                "what": item["what"][:_ITEM_CAP],
            }
        )

    return {
        "one_liner": one_liner[:140],
        "what_it_does": [x[:_ITEM_CAP] for x in what_it_does[:5]],
        "features": clean_features,
        "how_to_run": [x[:_ITEM_CAP] for x in how_to_run[:6]],
        "reusable_parts": clean_parts,
        "state": state[:200],
    }


def _validate_week(obj: Any) -> dict[str, Any] | None:
    if not isinstance(obj, dict) or not _WEEK_KEYS.issubset(obj.keys()):
        return None
    summary = obj.get("summary")
    highlights = obj.get("highlights")
    left_open = obj.get("left_open")
    if not isinstance(summary, str):
        return None
    if not isinstance(highlights, list) or not all(isinstance(x, str) for x in highlights):
        return None
    if not isinstance(left_open, list) or not all(isinstance(x, str) for x in left_open):
        return None
    return {
        "summary": summary[:600],
        "highlights": [x[:_ITEM_CAP] for x in highlights[:6]],
        "left_open": [x[:_ITEM_CAP] for x in left_open[:5]],
    }


def _validate_answer(obj: Any, kind: str) -> dict[str, Any] | None:
    return _validate_about(obj) if kind == "about" else _validate_week(obj)


def _iter_balanced_objects(text: str):
    """Yield parsed JSON dict objects from balanced {...} segments in text."""
    n = len(text)
    i = 0
    while i < n:
        if text[i] != "{":
            i += 1
            continue
        depth = 0
        in_str = False
        esc = False
        j = i
        while j < n:
            ch = text[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            parsed = json.loads(text[i : j + 1])
                        except ValueError:
                            parsed = None
                        if isinstance(parsed, dict):
                            yield parsed
                        i = j
                        break
            j += 1
        i += 1


def _extract_from_object(obj: dict[str, Any], kind: str) -> tuple[dict[str, Any] | None, str | None]:
    if "status" in obj and obj.get("status") != "SUCCESS":
        return None, f"Briefing tool returned status {obj.get('status')!r}."

    direct = _validate_answer(obj, kind)
    if direct is not None:
        return direct, None

    for field in _ENVELOPE_FIELDS:
        if field not in obj or obj[field] is None:
            continue
        val = obj[field]
        if isinstance(val, dict):
            cleaned = _validate_answer(val, kind)
            if cleaned is not None:
                return cleaned, None
        elif isinstance(val, str):
            s = val.strip()
            if not s:
                continue
            try:
                parsed = json.loads(s)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                cleaned = _validate_answer(parsed, kind)
                if cleaned is not None:
                    return cleaned, None
            for cand in _iter_balanced_objects(s):
                cleaned = _validate_answer(cand, kind)
                if cleaned is not None:
                    return cleaned, None
    return None, None


def _parse_output(stdout: str, kind: str) -> tuple[dict[str, Any] | None, str | None]:
    text = (stdout or "").strip()
    if not text:
        return None, "Briefing tool returned empty output."

    try:
        top = json.loads(text)
    except ValueError:
        top = None

    if isinstance(top, dict):
        cleaned, err = _extract_from_object(top, kind)
        if err is not None:
            return None, err
        if cleaned is not None:
            return cleaned, None

    for cand in _iter_balanced_objects(text):
        cleaned, err = _extract_from_object(cand, kind)
        if err is not None:
            return None, err
        if cleaned is not None:
            return cleaned, None

    return None, "Briefing output did not match the expected JSON format."


def _resolve_command(cfg: dict[str, Any]) -> tuple[list[str] | None, str | None]:
    raw_env = os.environ.get("CODESTATS_AGY", "").strip()
    if raw_env:
        try:
            cmd = json.loads(raw_env)
        except ValueError:
            return None, "CODESTATS_AGY is not valid JSON."
        if not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) and x for x in cmd):
            return None, "CODESTATS_AGY must be a non-empty JSON list of strings."
        return cmd, None
    agy = str(cfg.get("agy") or "agy").strip()
    if not agy:
        return None, "No agy command configured."
    return [agy], None


def _run_agy(prompt: str, schema: dict[str, Any], cfg: dict[str, Any]) -> tuple[str | None, str | None]:
    cmd_prefix, err = _resolve_command(cfg)
    if err is not None or cmd_prefix is None:
        return None, err or "No agy command configured."

    model = str(cfg.get("brief_model") or "gemini-4-neon-low").strip() or "gemini-4-neon-low"
    tmp_parent = Path(tempfile.mkdtemp(prefix="codestats-brief-"))
    try:
        work_dir = tmp_parent / "work"
        work_dir.mkdir(parents=True, exist_ok=True)
        schema_path = tmp_parent / "schema.json"
        schema_path.write_text(json.dumps(schema), encoding="utf-8")

        argv = [
            *cmd_prefix,
            "-p",
            prompt,
            "--model",
            model,
            "--output-format",
            "json",
            "--json-schema",
            str(schema_path),
            "--print-timeout",
            "180s",
        ]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        try:
            proc = subprocess.run(
                argv,
                cwd=str(work_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=AGY_TIMEOUT_SECONDS,
                creationflags=flags,
            )
        except subprocess.TimeoutExpired:
            return None, f"Briefing timed out after {AGY_TIMEOUT_SECONDS} s."
        except OSError as ex:
            return None, f"Could not run briefing tool: {ex}"

        if proc.returncode != 0:
            return None, f"Briefing tool exited with code {proc.returncode}."
        return proc.stdout, None
    finally:
        shutil.rmtree(tmp_parent, ignore_errors=True)


def _current_head(cid: str, commits_doc: dict[str, Any] | None = None) -> str:
    doc = commits_doc if isinstance(commits_doc, dict) else store.load_json(cid, "commits")
    if isinstance(doc, dict) and isinstance(doc.get("head"), str) and doc["head"]:
        return doc["head"]
    return ""


def generate(cid: str, kind: str) -> dict[str, Any]:
    """Generate and save a briefing ("about" or "week") for cid. Returns {"ok","error","data"}."""
    if kind not in ("about", "week"):
        return {"ok": False, "error": f"Unknown briefing kind: {kind}", "data": None}

    cfg = settings.load()
    if cfg.get("briefs") == "off":
        return {"ok": False, "error": "Briefings are turned off.", "data": None}

    core = store.load_scan(cid)
    if not isinstance(core, dict):
        return {"ok": False, "error": "Codebase has not been scanned yet.", "data": None}

    root_str = core.get("root") or store.root_for(cid) or ""
    root = Path(root_str) if root_str else Path("")
    commits_doc = store.load_json(cid, "commits")
    now = time.time()

    if kind == "about":
        raw_prompt = _build_about_prompt(cid, core, root, commits_doc)
        schema = _ABOUT_SCHEMA
    else:
        raw_prompt = _build_week_prompt(cid, commits_doc, now)
        schema = _WEEK_SCHEMA

    prompt = _finalize_prompt(raw_prompt)
    stdout, run_err = _run_agy(prompt, schema, cfg)
    if run_err is not None or stdout is None:
        return {"ok": False, "error": run_err or "Briefing failed.", "data": None}

    cleaned, parse_err = _parse_output(stdout, kind)
    if parse_err is not None or cleaned is None:
        return {"ok": False, "error": parse_err or "Invalid briefing output.", "data": None}

    head = _current_head(cid, commits_doc)
    entry = {"at": time.time(), "head": head, "data": cleaned}

    with _cid_lock(cid):
        existing = load(cid)
        existing[kind] = entry
        try:
            _write_atomic(_brief_path(cid), json.dumps(existing, indent=1))
        except OSError as ex:
            return {"ok": False, "error": f"Could not save briefing: {ex}", "data": None}

        if kind == "about":
            try:
                card = store.load_json(cid, "card")
                if isinstance(card, dict):
                    card["one_liner"] = cleaned["one_liner"]
                    store.save_json(cid, "card", card)
            except OSError:
                pass

    return {"ok": True, "error": None, "data": cleaned}


def reset_auto() -> bool:
    """Start a new automatic briefing round if settings permit and 20 h cooldown passed (R37)."""
    dkey = str(store.data_dir())
    cfg = settings.load()
    if cfg.get("briefs") != "auto":
        with _auto_lock:
            _auto_state.update({"data_dir": dkey, "allowed": False, "about": 0, "week": 0})
        return False

    now = time.time()
    meta_path = _auto_meta_path()
    with _auto_lock:
        try:
            raw = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = None
        if isinstance(raw, dict) and isinstance(raw.get("last_started"), (int, float)):
            if now - float(raw["last_started"]) < AUTO_COOLDOWN_SECONDS:
                _auto_state.update({"data_dir": dkey, "allowed": False, "about": 0, "week": 0})
                return False
        try:
            _write_atomic(meta_path, json.dumps({"last_started": now}, indent=1))
        except OSError:
            _auto_state.update({"data_dir": dkey, "allowed": False, "about": 0, "week": 0})
            return False
        _auto_state.update({"data_dir": dkey, "allowed": True, "about": 0, "week": 0})
        return True


def _commits_since_head(commits: list[dict[str, Any]], saved_head: str) -> int | None:
    """Return count of commits after saved_head, or None if saved_head is not found."""
    if not saved_head:
        return None
    for idx in range(len(commits) - 1, -1, -1):
        c = commits[idx]
        if not isinstance(c, dict):
            continue
        h = c.get("h")
        if isinstance(h, str) and h and (saved_head == h or saved_head.startswith(h) or h.startswith(saved_head)):
            return len(commits) - 1 - idx
    return None


def _needs_about(saved_about: dict[str, Any] | None, cur_head: str, commits: list[dict[str, Any]]) -> bool:
    if saved_about is None:
        return True
    if not cur_head:
        return False
    saved_head = saved_about.get("head") or ""
    if saved_head == cur_head:
        return False
    since = _commits_since_head(commits, saved_head)
    if since is None:
        return True
    return since >= AUTO_ABOUT_COMMITS_THRESHOLD


def _needs_week(saved_week: dict[str, Any] | None, commits: list[dict[str, Any]], now: float) -> bool:
    cutoff = now - WEEK_WINDOW_SECONDS
    has_recent = any(
        isinstance(c, dict) and isinstance(c.get("ts"), (int, float)) and float(c["ts"]) >= cutoff
        for c in commits
    )
    if not has_recent:
        return False
    if saved_week is None:
        return True
    at = saved_week.get("at")
    if not isinstance(at, (int, float)):
        return True
    return (now - float(at)) > AUTO_WEEK_STALE_SECONDS


def maybe_auto(ctx: Any) -> None:
    """Generate due automatic briefings for ctx during --scan-all, respecting limits and cooldown."""
    if settings.load().get("briefs") != "auto":
        return

    dkey = str(store.data_dir())
    with _auto_lock:
        if _auto_state["data_dir"] != dkey:
            need_init = True
        else:
            need_init = False
    if need_init:
        reset_auto()

    with _auto_lock:
        if not _auto_state["allowed"]:
            return

    cid = ctx.cid
    now = float(ctx.now)
    commits = ctx.commits if isinstance(ctx.commits, list) else []
    commits_doc = store.load_json(cid, "commits")
    cur_head = _current_head(cid, commits_doc)
    saved = load(cid)

    if _needs_about(saved.get("about"), cur_head, commits):
        run_about = False
        with _auto_lock:
            if _auto_state["allowed"] and _auto_state["about"] < AUTO_ABOUT_LIMIT:
                _auto_state["about"] += 1
                run_about = True
        if run_about:
            generate(cid, "about")

    if _needs_week(saved.get("week"), commits, now):
        run_week = False
        with _auto_lock:
            if _auto_state["allowed"] and _auto_state["week"] < AUTO_WEEK_LIMIT:
                _auto_state["week"] += 1
                run_week = True
        if run_week:
            generate(cid, "week")
