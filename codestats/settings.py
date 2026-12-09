"""User settings storage and validation (CONTRACTS 12, R29)."""
from __future__ import annotations

import json
import threading
from typing import Any

from codestats import store

DEFAULTS: dict[str, str | int] = {
    "editor": "code",
    "agy": "agy",
    "briefs": "auto",
    "brief_model": "gemini-4-neon-low",
    "lobby_poll_seconds": 60,
}

VALID_BRIEFS: tuple[str, ...] = ("auto", "button", "off")
MIN_POLL_SECONDS = 30
MAX_POLL_SECONDS = 600

_lock = threading.Lock()


def _coerce_poll(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        n = value
    elif isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            n = int(s)
        except ValueError:
            return None
    else:
        return None
    if MIN_POLL_SECONDS <= n <= MAX_POLL_SECONDS:
        return n
    return None


def _clean_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s or len(s) > 200 or "\n" in s or "\r" in s or "\0" in s:
        return None
    return s


def load() -> dict[str, Any]:
    """Load settings from settings.json, filling defaults for missing or invalid entries."""
    out: dict[str, Any] = dict(DEFAULTS)
    path = store.data_dir() / "settings.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if not isinstance(raw, dict):
        return out

    for key in ("editor", "agy", "brief_model"):
        if key in raw:
            cleaned = _clean_text(raw[key])
            if cleaned is not None:
                out[key] = cleaned
    if "briefs" in raw and isinstance(raw["briefs"], str):
        b = raw["briefs"].strip().lower()
        if b in VALID_BRIEFS:
            out["briefs"] = b
    if "lobby_poll_seconds" in raw:
        n = _coerce_poll(raw["lobby_poll_seconds"])
        if n is not None:
            out["lobby_poll_seconds"] = n
    return out


def save(changes: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist a partial or full settings update. Returns {"ok", "error"}."""
    if not isinstance(changes, dict):
        return {"ok": False, "error": "Invalid settings payload."}

    unknown = [k for k in changes if k not in DEFAULTS]
    if unknown:
        return {"ok": False, "error": f"Unknown setting: {unknown[0]}"}

    with _lock:
        cur = load()
        for key, value in changes.items():
            if key == "briefs":
                s = value.strip().lower() if isinstance(value, str) else ""
                if s not in VALID_BRIEFS:
                    return {"ok": False, "error": "Briefings must be auto, button, or off."}
                cur[key] = s
            elif key == "lobby_poll_seconds":
                n = _coerce_poll(value)
                if n is None:
                    return {
                        "ok": False,
                        "error": f"Lobby refresh must be a whole number from {MIN_POLL_SECONDS} to {MAX_POLL_SECONDS}.",
                    }
                cur[key] = n
            else:
                cleaned = _clean_text(value)
                if cleaned is None:
                    return {"ok": False, "error": f"Invalid value for {key}."}
                cur[key] = cleaned

        path = store.data_dir() / "settings.json"
        try:
            store._write_atomic(path, json.dumps(cur, indent=2))
        except OSError as ex:
            return {"ok": False, "error": f"Could not save settings: {ex}"}
        return {"ok": True, "error": None}
