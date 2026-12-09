"""Shared configuration constants for codestats."""
from __future__ import annotations

import re
from pathlib import Path

PORT = 8765
REPO = Path(__file__).resolve().parent.parent
RECENT_MAX = 100

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "env", "__pycache__", "dist", "build", ".next",
    "target", ".idea", ".vscode", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox",
    "coverage", "site-packages", ".gradle", "bin", "obj", ".cache", ".parcel-cache",
}

# extension -> (language, line-comment prefix, block comment (start, end) or None)
LANGS = {
    ".py": ("Python", "#", None), ".pyw": ("Python", "#", None),
    ".js": ("JavaScript", "//", ("/*", "*/")), ".mjs": ("JavaScript", "//", ("/*", "*/")),
    ".cjs": ("JavaScript", "//", ("/*", "*/")), ".jsx": ("JavaScript", "//", ("/*", "*/")),
    ".ts": ("TypeScript", "//", ("/*", "*/")), ".tsx": ("TypeScript", "//", ("/*", "*/")),
    ".html": ("HTML", None, ("<!--", "-->")), ".htm": ("HTML", None, ("<!--", "-->")),
    ".css": ("CSS", None, ("/*", "*/")), ".scss": ("CSS", "//", ("/*", "*/")),
    ".java": ("Java", "//", ("/*", "*/")), ".kt": ("Kotlin", "//", ("/*", "*/")),
    ".cs": ("C#", "//", ("/*", "*/")), ".go": ("Go", "//", ("/*", "*/")), ".rs": ("Rust", "//", ("/*", "*/")),
    ".c": ("C/C++", "//", ("/*", "*/")), ".h": ("C/C++", "//", ("/*", "*/")), ".cpp": ("C/C++", "//", ("/*", "*/")),
    ".hpp": ("C/C++", "//", ("/*", "*/")), ".swift": ("Swift", "//", ("/*", "*/")),
    ".rb": ("Ruby", "#", None), ".php": ("PHP", "//", ("/*", "*/")), ".lua": ("Lua", "--", None),
    ".sh": ("Shell", "#", None), ".bash": ("Shell", "#", None), ".ps1": ("PowerShell", "#", ("<#", "#>")),
    ".bat": ("Batch", "REM", None), ".cmd": ("Batch", "REM", None),
    ".sql": ("SQL", "--", ("/*", "*/")), ".r": ("R", "#", None),
    ".md": ("Markdown", None, None), ".json": ("JSON", None, None), ".yaml": ("YAML", "#", None),
    ".yml": ("YAML", "#", None), ".toml": ("TOML", "#", None), ".xml": ("XML", None, ("<!--", "-->")),
    ".ipynb": ("Notebook", None, None), ".vue": ("Vue", "//", ("<!--", "-->")), ".svelte": ("Svelte", "//", ("<!--", "-->")),
}
NOT_CODE = {"Markdown", "JSON", "YAML", "TOML", "XML", "Notebook"}  # counted, but not as "code"
TODO_RE = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b")
TEST_RE = re.compile(
    r"(^|[\\/])(tests?|__tests__|spec)([\\/])|(^|[\\/])test_[^\\/]*$|_test\.\w+$|\.(test|spec)\.\w+$",
    re.I,
)
MAX_TEXT = 2_000_000  # bytes; larger files count toward size only

# Secret detection patterns (CONTRACTS 6.6 + RULINGS R38, W13-10).
# Leading/trailing boundary guards prevent false positives on hyphenated words like
# "flask-sqlalchemy-migrations" or longer uppercase identifiers containing "AKIA".
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("AWS access key", re.compile(r"(?<![A-Za-z0-9_-])AKIA[0-9A-Z]{16}(?![A-Za-z0-9])")),
    ("Private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"(?<![A-Za-z0-9_-])gh[pousr]_[A-Za-z0-9]{36,}")),
    ("Slack token", re.compile(r"(?<![A-Za-z0-9_-])xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("API key", re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{20,}")),
    (
        "Password or key in code",
        re.compile(r"""(?i)(api[_-]?key|secret|token|passwd|password)\s*[:=]\s*["']([^"'\s]{12,})["']"""),
    ),
]

_SECRET_EXCLUDES = ("example", "xxxx", "your", "changeme", "<", "{", "$")


def _is_excluded_secret(value: str) -> bool:
    low = value.lower()
    if any(tok in low for tok in _SECRET_EXCLUDES):
        return True
    return len(set(value)) <= 1


def has_secret(line: str) -> bool:
    """Return True if a single line matches any CONTRACTS 6.6 secret pattern."""
    for kind, pat in SECRET_PATTERNS:
        if kind == "Password or key in code":
            for m in pat.finditer(line):
                val = m.group(2)
                if not _is_excluded_secret(val):
                    return True
        elif pat.search(line):
            return True
    return False


def redact_lines(text: str) -> str:
    """Replace every line matching a secret pattern with '[removed]'."""
    if not text:
        return ""
    out: list[str] = []
    for ln in text.splitlines(keepends=True):
        if ln.endswith("\r\n"):
            body, nl = ln[:-2], "\r\n"
        elif ln.endswith("\n") or ln.endswith("\r"):
            body, nl = ln[:-1], ln[-1]
        else:
            body, nl = ln, ""
        out.append(("[removed]" if has_secret(body) else body) + nl)
    return "".join(out)

