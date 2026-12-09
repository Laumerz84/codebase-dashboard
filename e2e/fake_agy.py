"""Fake `agy` CLI for briefing tests (standard library only).

Appends every invocation to FAKE_AGY_DIR\\calls.jsonl as:
  {"ts": float, "args": [...], "prompt": str}

Outputs the verified agy JSON envelope (RULINGS R37):
  {"conversation_id", "status": "SUCCESS", "response", "duration_seconds",
   "num_turns", "structured_output", "json_schema", "usage"}

Modes via FAKE_AGY_MODE:
  (unset / "ok")  valid answer for KIND: about or KIND: week
  "garbage"       prints `not json`
  "oversize"      valid envelope with strings/lists exceeding C 8 caps + an unknown key
  "error"         envelope with status="ERROR"
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path


def _parse_args(argv: list[str]) -> tuple[str, str]:
    prompt = ""
    schema_path = ""
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-p", "--prompt") and i + 1 < len(argv):
            prompt = argv[i + 1]
            i += 2
        elif a.startswith("--prompt="):
            prompt = a.split("=", 1)[1]
            i += 1
        elif a.startswith("-p="):
            prompt = a.split("=", 1)[1]
            i += 1
        elif a == "--json-schema" and i + 1 < len(argv):
            schema_path = argv[i + 1]
            i += 2
        elif a.startswith("--json-schema="):
            schema_path = a.split("=", 1)[1]
            i += 1
        else:
            i += 1
    return prompt, schema_path


def _detect_kind(prompt: str) -> str:
    for line in prompt.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.upper().startswith("KIND:"):
            kind = s.split(":", 1)[1].strip().lower()
            return "week" if kind == "week" else "about"
        break
    return "about"


def _normal_answer(kind: str) -> dict:
    if kind == "week":
        return {
            "summary": "Recent commits updated the application and utilities.",
            "highlights": ["Updated src/app.py and src/util.js."],
            "left_open": ["Uncommitted files remain in the working copy."],
        }
    return {
        "one_liner": "Sample codebase used for automated dashboard checks.",
        "what_it_does": ["Implements a small demo application with tests and utilities."],
        "features": [{"name": "Core app", "what": "Primary application entry point."}],
        "how_to_run": ["python src/app.py"],
        "reusable_parts": [
            {"name": "Utilities", "where": "src/util.js", "what": "Shared helper functions."}
        ],
        "state": "Active repository.",
    }


def _oversize_answer(kind: str) -> dict:
    if kind == "week":
        return {
            "summary": "W" * 900,
            "highlights": [f"highlight-{i}-" + "h" * 300 for i in range(10)],
            "left_open": [f"left-open-{i}-" + "o" * 300 for i in range(10)],
            "extra_unknown_key": "must be dropped",
        }
    return {
        "one_liner": "X" * 300,
        "what_it_does": [f"does-{i}-" + "a" * 300 for i in range(10)],
        "features": [
            {"name": f"feat-{i}-" + "n" * 180, "what": "w" * 300}
            for i in range(20)
        ],
        "how_to_run": [f"run-{i}-" + "c" * 300 for i in range(10)],
        "reusable_parts": [
            {
                "name": f"part-{i}-" + "p" * 180,
                "where": "src/" + "d" * 180,
                "what": "w" * 300,
            }
            for i in range(15)
        ],
        "state": "S" * 400,
        "extra_unknown_key": "must be dropped",
    }


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    prompt, schema_path = _parse_args(args)
    kind = _detect_kind(prompt)

    out_dir = os.environ.get("FAKE_AGY_DIR", "").strip()
    if out_dir:
        p = Path(out_dir)
        p.mkdir(parents=True, exist_ok=True)
        rec = {"ts": time.time(), "args": args, "prompt": prompt}
        with (p / "calls.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")

    mode = os.environ.get("FAKE_AGY_MODE", "").strip().lower()
    if mode == "garbage":
        sys.stdout.write("not json\n")
        sys.stdout.flush()
        return 0

    schema_obj: dict = {}
    if schema_path:
        try:
            schema_obj = json.loads(Path(schema_path).read_text(encoding="utf-8"))
        except Exception:
            schema_obj = {}

    if mode == "error":
        envelope = {
            "conversation_id": "fake-agy-conv-err",
            "status": "ERROR",
            "response": "",
            "duration_seconds": 0.01,
            "num_turns": 1,
            "structured_output": None,
            "json_schema": schema_obj,
            "usage": {"input_tokens": 0, "output_tokens": 0},
        }
        sys.stdout.write(json.dumps(envelope) + "\n")
        sys.stdout.flush()
        return 0

    data = _oversize_answer(kind) if mode == "oversize" else _normal_answer(kind)
    envelope = {
        "conversation_id": "fake-agy-conv-1",
        "status": "SUCCESS",
        "response": json.dumps(data) + "\n",
        "duration_seconds": 0.05,
        "num_turns": 1,
        "structured_output": data,
        "json_schema": schema_obj,
        "usage": {"input_tokens": 100, "output_tokens": 50},
    }
    sys.stdout.write(json.dumps(envelope) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
