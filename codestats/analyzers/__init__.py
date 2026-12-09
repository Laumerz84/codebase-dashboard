"""Analyzer registry and isolated runner (CONTRACTS 4, R8).

Approved rules (R0b, R8):
- Analyzers run in ORDER, each inside its own try/except.
- A module that fails to import is saved with "v": 0, "ok": False, "data": {}.
- A failed analyzer clears ctx.result(name) so downstream analyzers see None.
"""
from __future__ import annotations

import importlib
import time
from collections.abc import Callable
from typing import Any

from codestats import store
from codestats.context import ScanContext

ORDER: list[str] = [
    "history",
    "tangle",
    "coupling",
    "duplicates",
    "imports",
    "secrets",
    "untested",
    "timelapse",
    "sessions",
    "health",
]


def run_all(
    ctx: ScanContext,
    on_step: Callable[[str], Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Run every analyzer in ORDER, saving each envelope to cache/<cid>/<name>.json."""
    summary: dict[str, dict[str, Any]] = {}
    for name in ORDER:
        if on_step is not None:
            on_step(name)
        t0 = time.perf_counter()
        version = 0
        ok = False
        error: str | None = None
        data: dict[str, Any] = {}
        try:
            mod = importlib.import_module(f"codestats.analyzers.{name}")
            version = int(getattr(mod, "VERSION", 1))
            res = mod.analyze(ctx)
            if not isinstance(res, dict):
                raise TypeError(f"{name}.analyze returned {type(res).__name__}, expected dict")
            data = res
            ok = True
        except Exception as ex:
            ok = False
            error = f"{type(ex).__name__}: {ex}"
            data = {}
        seconds = round(time.perf_counter() - t0, 3)
        envelope = {
            "v": version,
            "at": time.time(),
            "seconds": seconds,
            "ok": ok,
            "error": error,
            "data": data if ok else {},
        }
        store.save_json(ctx.cid, name, envelope)
        ctx.set_result(name, data if ok else None)
        summary[name] = {"ok": ok, "seconds": seconds, "error": error}
    return summary
