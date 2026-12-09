"""Health score and grade analyzer (v3 calibrated rubric + plain-English drivers).

Scoring rubric (starts at 100, 7 checks whose caps sum to 100):
- Folders with 0 lines of source code (e.g. JSON/Markdown-only or empty folders) in analyze(ctx)
  return score=None, grade=None ("No code files to grade") instead of a misleading 'A'.
- Pure function score(inputs) accepts keys: test_ratio, tangle_functions, tangle_over_10,
  dup_lines, loc, untested_hot, secrets, test_secrets, cycles, is_git, dirty, ahead, has_remote.
  Missing keys or None values incur penalty 0.0 with detail "not measured".
- Parts in stable 7-item order:
  1. "Tests" (cap 18): (0.30 - test_ratio) * 60 when test_ratio < 0.30, else 0.
     A project with 0 tests loses 18 points (max score 82 = B, so untested code never gets an A).
  2. "Tangle" (cap 18): max(0, (pct - 5.0) * 0.40) where pct = tangle_over_10 / tangle_functions * 100.
     Up to 5% tangled functions is free; hits cap 18 at 50%+.
  3. "Duplicated code" (cap 18): min(18, (dup_lines / loc) * 100 * 0.75) (hits cap 18 at 24%+).
  4. "Busy files without tests" (cap 8): min(8, 0.5 * untested_hot).
  5. "Possible secrets" (cap 20): min(20, 10 * secrets).
     In analyze(ctx), findings in test/smoke/fixture/example paths are excluded from the
     penalty count and noted transparently in detail.
  6. "Import loops" (cap 8): min(8, 1.5 * cycles).
  7. "Loose ends" (cap 10): missing when is_git is None ("not measured"); 9 when is_git
     is False ("not a git repository (no history or backup)"); when is_git is True:
     +2 if 1<=dirty<=10 (+4 if >10), +2 if 1<=ahead<=10 (+4 if >10), +4 if has_remote is False,
     capped at 10.
- Final score = max(0, round(100 - sum(raw_capped_penalties))).
  Grade thresholds: A >= 88, B >= 74, C >= 58, D >= 42, else F.
  parts = [[label, round(penalty, 1), detail], ...].
"""
from __future__ import annotations

import re
from typing import Any

from codestats.config import NOT_CODE, TEST_RE
from codestats.context import ScanContext

NAME = "health"
VERSION = 3

PART_CAPS: dict[str, int] = {
    "Tests": 18,
    "Tangle": 18,
    "Duplicated code": 18,
    "Busy files without tests": 8,
    "Possible secrets": 20,
    "Import loops": 8,
    "Loose ends": 10,
}

PART_TARGETS: dict[str, str] = {
    "Tests": "full credit at 0.30+ test/code ratio",
    "Tangle": "first 5% of functions over score 10 free",
    "Duplicated code": "0% copy-pasted blocks >= 8 lines",
    "Busy files without tests": "tests covering hot/large files",
    "Possible secrets": "0 hardcoded keys in app code",
    "Import loops": "0 circular module imports",
    "Loose ends": "git repo + remote backup + clean tree",
}

_SHORT_DRIVER: dict[str, str] = {
    "Tests": "low tests",
    "Tangle": "tangled funcs",
    "Duplicated code": "duplication",
    "Busy files without tests": "untested hot files",
    "Possible secrets": "secrets",
    "Import loops": "import loops",
    "Loose ends": "git/loose ends",
}

_TEST_SMOKE_DIR_RE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|e2e|\.shots|shots|fixtures?|examples?|mocks?|testdata)(?:/|$)",
    re.I,
)
_TEST_SMOKE_FILE_RE = re.compile(
    r"(?:^|/)(?:smoke|dev_smoke|fake_|mock_|fixture_|check_)",
    re.I,
)


def _num(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _nonneg_int(value: Any) -> int | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0, int(value))
    return None


def _grade(value: int) -> str:
    if value >= 88:
        return "A"
    if value >= 74:
        return "B"
    if value >= 58:
        return "C"
    if value >= 42:
        return "D"
    return "F"


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    word = singular if count == 1 else (plural or f"{singular}s")
    return f"{count} {word}"


def is_test_or_smoke_path(rel_path: str) -> bool:
    """Return True when rel_path is inside a test, e2e, smoke, fixture, or example path."""
    norm = (rel_path or "").replace("\\", "/")
    if not norm:
        return False
    if TEST_RE.search(norm) or _TEST_SMOKE_DIR_RE.search(norm) or _TEST_SMOKE_FILE_RE.search(norm):
        return True
    return False


def drivers_summary(health_data: dict[str, Any] | None, limit: int = 2) -> str:
    """Return a short plain-English summary of the largest grade deductions."""
    if not isinstance(health_data, dict):
        return ""
    if health_data.get("grade") is None:
        reason = str(health_data.get("unscored_reason") or "").strip()
        return reason or "No code files to grade"
    parts = health_data.get("parts")
    if not isinstance(parts, list) or not parts:
        return ""
    ranked: list[tuple[float, str]] = []
    for item in parts:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        label = str(item[0] or "")
        try:
            pen = float(item[1])
        except (TypeError, ValueError):
            pen = 0.0
        if pen >= 0.5:
            short = _SHORT_DRIVER.get(label, label.lower())
            ranked.append((pen, f"-{pen:g} {short}"))
    if not ranked:
        return "No deductions"
    ranked.sort(key=lambda pair: -pair[0])
    return ", ".join(txt for _, txt in ranked[: max(1, limit)])


def drivers_tooltip(health_data: dict[str, Any] | None) -> str:
    """Return a readable multi-line hover tooltip explaining the grade, score, and deductions."""
    if not isinstance(health_data, dict):
        return ""
    grade = health_data.get("grade")
    sc = health_data.get("score")
    if grade is None:
        reason = str(health_data.get("unscored_reason") or "No source-code files to grade")
        return f"Unscored (–): {reason}"
    head = f"Health grade {grade} ({int(sc)} / 100) — starts at 100:" if isinstance(sc, (int, float)) else f"Health grade {grade}"
    parts = health_data.get("parts")
    if not isinstance(parts, list):
        return head
    items: list[tuple[float, str]] = []
    for entry in parts:
        if not isinstance(entry, (list, tuple)) or len(entry) < 3:
            continue
        label = str(entry[0] or "")
        try:
            pen = float(entry[1])
        except (TypeError, ValueError):
            pen = 0.0
        detail = str(entry[2] or "")
        cap = PART_CAPS.get(label)
        cap_s = f"/{cap}" if cap else ""
        if pen > 0:
            items.append((pen, f"• -{pen:g}{cap_s} {label}: {detail}"))
    items.sort(key=lambda pair: -pair[0])
    if not items:
        return f"{head}\n• No deductions (all 7 checks passed)"
    return head + "\n" + "\n".join(txt for _, txt in items)


def score(inputs: dict[str, Any] | None) -> dict[str, Any]:
    """Compute health score, grade, and per-part penalties from pure inputs."""
    data = inputs if isinstance(inputs, dict) else {}
    raw_penalties: list[float] = []
    parts: list[list[Any]] = []

    def add(label: str, penalty: float, detail: str) -> None:
        raw_penalties.append(penalty)
        parts.append([label, round(penalty, 1), detail])

    # 1. Tests (cap 18; full credit at test_ratio >= 0.30)
    test_ratio = _num(data.get("test_ratio"))
    if test_ratio is None:
        add("Tests", 0.0, "not measured")
    else:
        penalty = min(18.0, max(0.0, (0.30 - test_ratio) * 60.0)) if test_ratio < 0.30 else 0.0
        add("Tests", penalty, f"test ratio {test_ratio:.2f} (target 0.30+)")

    # 2. Tangle (cap 18; first 5% of functions over 10 are free, full cap at 50%)
    tangle_functions = _nonneg_int(data.get("tangle_functions"))
    tangle_over_10 = _nonneg_int(data.get("tangle_over_10"))
    if tangle_functions is None or tangle_over_10 is None:
        add("Tangle", 0.0, "not measured")
    elif tangle_functions == 0:
        add("Tangle", 0.0, "0 functions parsed")
    else:
        pct = (tangle_over_10 / tangle_functions) * 100.0
        penalty = min(18.0, max(0.0, (pct - 5.0) * 0.40))
        add("Tangle", penalty, f"{tangle_over_10} of {tangle_functions} functions over 10 ({pct:.1f}%)")

    # 3. Duplicated code (cap 18; 0.75 pts per 1% duplicated LOC, full cap at 24%)
    dup_lines = _nonneg_int(data.get("dup_lines"))
    loc = _nonneg_int(data.get("loc"))
    if dup_lines is None or loc is None or loc <= 0:
        add("Duplicated code", 0.0, "not measured")
    else:
        pct = (dup_lines / loc) * 100.0
        penalty = min(18.0, max(0.0, pct * 0.75))
        if dup_lines == 0:
            detail = "0 duplicated lines"
        else:
            detail = f"{_plural(dup_lines, 'duplicated line')} ({pct:.1f}% of {loc:,})"
        add("Duplicated code", penalty, detail)

    # 4. Busy files without tests (cap 8; 0.5 pts per file)
    untested_hot = _nonneg_int(data.get("untested_hot"))
    if untested_hot is None:
        add("Busy files without tests", 0.0, "not measured")
    else:
        penalty = min(8.0, untested_hot * 0.5)
        add("Busy files without tests", penalty, f"{_plural(untested_hot, 'busy file')} without tests")

    # 5. Possible secrets (cap 20; 10 pts per non-test finding)
    secrets = _nonneg_int(data.get("secrets"))
    test_secrets = _nonneg_int(data.get("test_secrets")) or 0
    if secrets is None:
        add("Possible secrets", 0.0, "not measured")
    else:
        penalty = min(20.0, secrets * 10.0)
        detail = _plural(secrets, "possible secret")
        if test_secrets > 0:
            detail += f" ({test_secrets} in test/smoke files ignored)"
        add("Possible secrets", penalty, detail)

    # 6. Import loops (cap 8; 1.5 pts per cycle)
    cycles = _nonneg_int(data.get("cycles"))
    if cycles is None:
        add("Import loops", 0.0, "not measured")
    else:
        penalty = min(8.0, cycles * 1.5)
        add("Import loops", penalty, _plural(cycles, "import loop"))

    # 7. Loose ends & git hygiene (cap 10)
    is_git = data.get("is_git")
    if is_git is None:
        add("Loose ends", 0.0, "not measured")
    elif not is_git:
        add("Loose ends", 9.0, "not a git repository (no history or backup)")
    else:
        dirty = _nonneg_int(data.get("dirty")) or 0
        ahead = _nonneg_int(data.get("ahead")) or 0
        has_remote = data.get("has_remote")
        raw = 0.0
        notes: list[str] = []
        if dirty > 0:
            raw += 4.0 if dirty > 10 else 2.0
            notes.append(f"{dirty} uncommitted")
        if ahead > 0:
            raw += 4.0 if ahead > 10 else 2.0
            notes.append(f"{ahead} unpushed")
        if has_remote is False:
            raw += 4.0
            notes.append("no remote backup")
        penalty = min(10.0, raw)
        add("Loose ends", penalty, ", ".join(notes) if notes else "none")

    final_score = max(0, int(round(100.0 - sum(raw_penalties))))
    return {
        "score": final_score,
        "grade": _grade(final_score),
        "parts": parts,
    }


def analyze(ctx: ScanContext) -> dict[str, Any]:
    """Gather health inputs from ctx.core and earlier analyzer results and score them."""
    core = ctx.core if isinstance(ctx.core, dict) else {}

    langs = core.get("langs")
    if isinstance(langs, dict):
        loc: int | None = sum(
            int(v.get("code", 0))
            for k, v in langs.items()
            if k not in NOT_CODE and isinstance(v, dict)
        )
    else:
        loc = None

    src = core.get("src")
    test = core.get("test")
    src_lines = (_nonneg_int(src.get("lines")) or 0) if isinstance(src, dict) else 0
    test_lines = (_nonneg_int(test.get("lines")) or 0) if isinstance(test, dict) else 0

    # Empty or data/docs-only folders (0 lines of code) are unscored ('–'), never given a fake 'A'.
    if loc == 0 or (loc is None and src_lines == 0 and test_lines == 0):
        return {
            "score": None,
            "grade": None,
            "unscored_reason": "No source-code files to grade (data or docs only)",
            "parts": [],
        }

    if (
        isinstance(src, dict)
        and isinstance(test, dict)
        and _nonneg_int(src.get("lines")) is not None
        and _nonneg_int(test.get("lines")) is not None
    ):
        test_ratio: float | None = (test_lines / src_lines) if src_lines > 0 else 0.0
    else:
        test_ratio = None

    tangle_data = ctx.result("tangle")
    tangle_totals = tangle_data.get("totals") if isinstance(tangle_data, dict) else None
    if isinstance(tangle_totals, dict):
        tangle_functions = _nonneg_int(tangle_totals.get("functions"))
        tangle_over_10 = _nonneg_int(tangle_totals.get("over_10_score"))
    else:
        tangle_functions = None
        tangle_over_10 = None

    dup_data = ctx.result("duplicates")
    dup_lines = _nonneg_int(dup_data.get("dup_lines")) if isinstance(dup_data, dict) else None

    untested_data = ctx.result("untested")
    untested_hot = (
        len(untested_data["untested_hot"])
        if isinstance(untested_data, dict) and isinstance(untested_data.get("untested_hot"), list)
        else None
    )

    secrets_data = ctx.result("secrets")
    if isinstance(secrets_data, dict) and isinstance(secrets_data.get("findings"), list):
        app_secrets = 0
        test_secrets = 0
        for finding in secrets_data["findings"]:
            fpath = str(finding[0]) if isinstance(finding, (list, tuple)) and finding else ""
            if is_test_or_smoke_path(fpath):
                test_secrets += 1
            else:
                app_secrets += 1
        secrets_count: int | None = app_secrets
    else:
        secrets_count = None
        test_secrets = 0

    imports_data = ctx.result("imports")
    cycles_count = (
        len(imports_data["cycles"])
        if isinstance(imports_data["cycles"] if isinstance(imports_data, dict) and "cycles" in imports_data else None, list)
        else None
    )

    raw_is_git = core.get("is_git")
    if isinstance(raw_is_git, bool):
        is_git: bool | None = raw_is_git
        if is_git:
            g = core.get("git")
            if isinstance(g, dict):
                dirty = _nonneg_int(g.get("dirty"))
                ahead = _nonneg_int(g.get("ahead"))
                has_remote = bool(g["has_remote"]) if g.get("has_remote") is not None else None
            else:
                dirty = None
                ahead = None
                has_remote = None
        else:
            dirty = None
            ahead = None
            has_remote = None
    else:
        is_git = None
        dirty = None
        ahead = None
        has_remote = None

    return score({
        "test_ratio": test_ratio,
        "tangle_functions": tangle_functions,
        "tangle_over_10": tangle_over_10,
        "dup_lines": dup_lines,
        "loc": loc,
        "untested_hot": untested_hot,
        "secrets": secrets_count,
        "test_secrets": test_secrets,
        "cycles": cycles_count,
        "is_git": is_git,
        "dirty": dirty,
        "ahead": ahead,
        "has_remote": has_remote,
    })
