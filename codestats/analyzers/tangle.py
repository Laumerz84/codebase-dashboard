"""Function length and tangle score analyzer (CONTRACTS 6.2, R8, R42-R51).

Approved counting rules (R0b, W09-7..W09-12):
- Supported languages:
  - Python (exact, ast): every `def` / `async def`, named by enclosing class/function
    scope stack joined with `.` (e.g. `Class.method`, `outer.inner`).
    Length = `end_lineno - lineno + 1`.
    Score = 1 + count of: `If` (each `elif` is a nested `If`), `For`, `AsyncFor`, `While`,
    `ExceptHandler`, `IfExp`, every `match_case` (including `case _:`; guards add only
    their own `BoolOp`/`IfExp`), every comprehension `for` and every comprehension `if`,
    and `len(values) - 1` for each `BoolOp` (`and`/`or`).
    Nested `FunctionDef`/`AsyncFunctionDef` nodes count only for the nested function.
    Statements directly in a local `ClassDef` body count in the enclosing function; its
    methods count only for themselves.
    Files raising `SyntaxError`/`ValueError` in `ast.parse` are skipped as 0 functions.
  - Estimated (`JavaScript`, `TypeScript`, `Java`, `C#`, `Go`, `Rust`, `C/C++`, `Kotlin`,
    `Swift`, `PHP`; `exact=False`):
    Comments and string/char literals are stripped to spaces (preserving newlines) before
    opener detection, `{}` matching, and token counting.
    A function starts on a stripped line ending in `{` matching a function-like opener:
    named arrow (`const foo = (...) => {`, `obj.foo = ... => {`, `foo: (...) => {`;
    anonymous callbacks such as `arr.map(x => {` are ignored), `function name(`,
    Go `func (r *T) Name(` / `func name(`, Swift `func name(`, Rust `fn name(`,
    Kotlin `fun name(`, or `name(...) {` (excluding control keywords, preprocessor `#`,
    and `.name(` calls; allowing return types/qualifiers between `)` and `{`).
    Length runs to the matching `}` (or EOF if unclosed). Nested openers inside an outer
    function body are skipped until the outer `}` closes.
    Score = 1 + occurrences inside `{ ... }` (from the opening `{` through the matching `}`)
    of words `if`, `for`, `while`, `case`, `catch`, operators `&&`, `||`, and standalone `?`
    (excluding `?.`, `??`, `?:`, `<?`, `?>`).
- Per-file cache (R8): `ctx.per_file("tangle", VERSION, ...)` stores
  `[[name, line, length, score, exact], ...]` for every function in the file (sorted by
  `(-score, -length, line, name)`), or `[]` when a file has 0 functions.
- Aggregation:
  - `files` omits 0-function files; each entry is `[functions, max_length, max_score, sum_score]`.
  - `functions` is the top 200 across all files sorted by `(-score, -length, path, line, name)`.
  - `totals` aggregates over ALL functions across all files using strict `length > 50`
    and `score > 10`.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

from codestats.config import LANGS
from codestats.context import ScanContext

NAME = "tangle"
VERSION = 1

ESTIMATED_LANGUAGES: frozenset[str] = frozenset({
    "JavaScript",
    "TypeScript",
    "Java",
    "C#",
    "Go",
    "Rust",
    "C/C++",
    "Kotlin",
    "Swift",
    "PHP",
})
SUPPORTED_LANGUAGES: frozenset[str] = frozenset({"Python"}) | ESTIMATED_LANGUAGES

_CONTROL_KEYWORDS: frozenset[str] = frozenset({
    "if", "elif", "else", "for", "foreach", "while", "do", "switch", "case", "catch",
    "try", "finally", "with", "when", "match", "lock", "using", "synchronized", "return",
    "throw", "yield", "await", "new", "delete", "typeof", "sizeof", "instanceof", "select",
    "defer", "go", "unsafe", "fixed", "checked", "unchecked", "assert", "macro_rules",
    "class", "struct", "enum", "interface", "namespace", "trait", "impl", "type", "module",
})

_PREFIX_FORBIDDEN: frozenset[str] = frozenset({
    "if", "else", "for", "foreach", "while", "do", "switch", "case", "catch",
    "return", "throw", "yield", "await", "new", "delete", "typeof", "sizeof",
    "select", "defer", "go", "assert",
})

_REGEX_PREV_KEYWORDS: frozenset[str] = frozenset({
    "return", "case", "typeof", "throw", "in", "of", "new", "void",
    "delete", "yield", "await", "else", "do",
})

_RUST_CHAR_RE = re.compile(r"'(?:\\(?:u\{[0-9a-fA-F_]+\}|x[0-9a-fA-F]{2}|.)|[^'\\\n])'")
_WORD_TAIL_RE = re.compile(r"([A-Za-z_$][\w$]*)$")
_TOKEN_JUMP_RE = re.compile(r'//|/\*|"""|["\'`{}#]')
_JS_TOKEN_JUMP_RE = re.compile(r'//|/\*|["\'`{}/]')

# Opener regexes applied to comment/string-stripped lines ending in '{'.
_ARROW_ASSIGN_RE = re.compile(
    r"^(?:(?:export\s+(?:default\s+)?)?(?:const|let|var)\s+)?"
    r"(?:[A-Za-z_$][\w$]*\.)*([A-Za-z_$][\w$]*)\s*"
    r"(?::[^={]+)?=\s*"
    r"(?:async\s+)?(?:<[^>]*>\s*)?"
    r"(?:\([^;{]*\)|[A-Za-z_$][\w$]*)\s*"
    r"(?::[^={]+)?=>\s*\{$"
)
_ARROW_PROP_RE = re.compile(
    r"^([A-Za-z_$][\w$]*)\s*:\s*"
    r"(?:async\s+)?(?:<[^>]*>\s*)?"
    r"(?:\([^;{]*\)|[A-Za-z_$][\w$]*)\s*"
    r"(?::[^={]+)?=>\s*\{$"
)
_FUNC_ASSIGN_RE = re.compile(
    r"^(?:(?:export\s+(?:default\s+)?)?(?:const|let|var)\s+)?"
    r"(?:[A-Za-z_$][\w$]*\.)*([A-Za-z_$][\w$]*)\s*=\s*"
    r"(?:async\s+)?function\s*\*?\s*(?:[A-Za-z_$][\w$]*)?\s*"
    r"(?:<[^>]*>)?\s*\([^;{]*\)[^{;=]*\{$"
)
_JS_PHP_FUNC_RE = re.compile(
    r"^(?:[A-Za-z_][\w\s]*\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*"
    r"(?:<[^>]*>)?\s*\([^;{]*\)[^{;=]*\{$"
)
_GO_METHOD_RE = re.compile(
    r"^func\s*\(\s*(?:[A-Za-z_]\w*\s+)?\*?([A-Za-z_]\w*)(?:\[[^\]]*\])?\s*\)\s*"
    r"([A-Za-z_]\w*)(?:\[[^\]]*\])?\s*\([^;{]*\)[^{;=]*\{$"
)
_GO_SWIFT_FUNC_RE = re.compile(
    r"^(?:[A-Za-z_][\w\s@()]*\s+)?func\s+([A-Za-z_]\w*)(?:<[^>]*>|\[[^\]]*\])?\s*"
    r"\([^;{]*\)[^{;=]*\{$"
)
_RUST_FN_RE = re.compile(
    r"^(?:[^;{}=()]*\s+)?fn\s+([A-Za-z_]\w*)(?:<[^>]*>)?\s*"
    r"\([^;{]*\)[^{;=]*\{$"
)
_KOTLIN_FUN_RE = re.compile(
    r"^(?:[^;{}=()]*\s+)?fun\s+(?:<[^>]*>\s+)?(?:([A-Za-z_]\w*)\.)?([A-Za-z_]\w*)\s*"
    r"(?:<[^>]*>)?\s*\([^;{]*\)[^{;=]*\{$"
)
_GENERAL_FUNC_RE = re.compile(
    r"^([^();={}.?,#]*?)\b(~?[A-Za-z_$][\w$]*(?:::[~A-Za-z_][\w$]*)?)\s*"
    r"(?:<[^<>]*>)?\s*\([^;{]*\)[^{;=]*\{$"
)

_EST_SCORE_RE = re.compile(r"\b(?:if|for|while|case|catch)\b|&&|\|\||(?<![?<])\?(?![?.:>])")


# ----------------------------------------------------------------------------- Python (exact AST)

def _python_function_score(func_node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    """Compute tangle score for one Python function, excluding nested defs."""
    score = 1
    stack: list[ast.AST] = list(ast.iter_child_nodes(func_node))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # Nested function's nodes count for the nested function only.
            continue
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.match_case)):
            score += 1
        elif isinstance(node, ast.comprehension):
            score += 1 + len(node.ifs)
        elif isinstance(node, ast.BoolOp):
            score += max(0, len(node.values) - 1)
        stack.extend(ast.iter_child_nodes(node))
    return score


def _analyze_python(text: str) -> list[list[Any]]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, TypeError):
        return []

    rows: list[list[Any]] = []

    def visit(node: ast.AST, scope: list[str]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                full_name = ".".join((*scope, child.name))
                line = int(child.lineno)
                end_line = int(child.end_lineno or line)
                length = max(1, end_line - line + 1)
                score = _python_function_score(child)
                rows.append([full_name, line, length, score, True])
                visit(child, [*scope, child.name])
            elif isinstance(child, ast.ClassDef):
                visit(child, [*scope, child.name])
            else:
                visit(child, scope)

    visit(tree, [])
    rows.sort(key=lambda r: (-r[3], -r[2], r[1], r[0]))
    return rows


# ----------------------------------------------------------------------------- Estimated languages

def _mask_newlines_only(segment: str) -> str:
    """Replace every non-newline character with a space so line numbers stay exact."""
    if "\n" not in segment:
        return " " * len(segment)
    return "\n".join(" " * len(part) for part in segment.split("\n"))


def _can_start_js_regex(out_parts: list[str]) -> bool:
    """Heuristic: return True if a `/` at the current position can begin a JS/TS regex literal."""
    tail = "".join(out_parts[-4:]).rstrip()
    if not tail:
        return True
    last = tail[-1]
    if last in "(=,:[!&|?{};+~^<>-*%":
        return True
    m = _WORD_TAIL_RE.search(tail)
    return bool(m and m.group(1) in _REGEX_PREV_KEYWORDS)


def _scan_js_regex(text: str, start: int) -> int | None:
    """If a single-line JS/TS regex literal starts at `start`, return index after closing `/`."""
    n = len(text)
    i = start + 1
    in_class = False
    while i < n:
        ch = text[i]
        if ch == "\n":
            return None
        if ch == "\\":
            i += 2
            continue
        if ch == "[":
            in_class = True
        elif ch == "]" and in_class:
            in_class = False
        elif ch == "/" and not in_class:
            return i + 1
        i += 1
    return None


def _strip_comments_and_strings(text: str, lang: str) -> str:
    """Replace comments and string/char literals with spaces while preserving newlines."""
    is_js = lang in ("JavaScript", "TypeScript")
    is_rust = lang == "Rust"
    is_php = lang == "PHP"
    is_go = lang == "Go"
    has_triple = lang in ("Java", "Kotlin", "Swift", "C#")
    jump = _JS_TOKEN_JUMP_RE if is_js else _TOKEN_JUMP_RE

    out: list[str] = []
    n = len(text)
    pos = 0
    # Tracks active JS/TS template-literal ${ ... } brace depths.
    tpl_depths: list[int] = []

    def consume_template_body(start: int) -> int:
        i = start
        while i < n:
            ch = text[i]
            if ch == "\\":
                end = min(n, i + 2)
                out.append(_mask_newlines_only(text[i:end]))
                i = end
                continue
            if ch == "`":
                out.append(" ")
                return i + 1
            if ch == "$" and i + 1 < n and text[i + 1] == "{":
                out.append("  ")
                tpl_depths.append(0)
                return i + 2
            out.append("\n" if ch == "\n" else " ")
            i += 1
        return n

    while pos < n:
        m = jump.search(text, pos)
        if m is None:
            out.append(text[pos:])
            break
        if m.start() > pos:
            out.append(text[pos:m.start()])
        tok = m.group(0)
        i = m.start()

        if tok == "//":
            nl = text.find("\n", i)
            end = n if nl == -1 else nl
            out.append(" " * (end - i))
            pos = end
        elif tok == "/*":
            end = text.find("*/", i + 2)
            end = n if end == -1 else end + 2
            out.append(_mask_newlines_only(text[i:end]))
            pos = end
        elif tok == "#":
            if is_php and (i + 1 >= n or text[i + 1] != "["):
                nl = text.find("\n", i)
                end = n if nl == -1 else nl
                out.append(" " * (end - i))
                pos = end
            else:
                out.append("#")
                pos = i + 1
        elif tok == '"""':
            if has_triple:
                end = text.find('"""', i + 3)
                end = n if end == -1 else end + 3
                out.append(_mask_newlines_only(text[i:end]))
                pos = end
            else:
                # Normal double-quoted empty string "" followed by another "
                out.append("  ")
                pos = i + 2
        elif tok == '"':
            j = i + 1
            while j < n:
                c = text[j]
                if c == "\\":
                    j += 2
                    continue
                if c == '"':
                    j += 1
                    break
                if c == "\n":
                    break
                j += 1
            out.append(" " * (j - i))
            pos = j
        elif tok == "'":
            if is_rust:
                rm = _RUST_CHAR_RE.match(text, i)
                if rm:
                    out.append(" " * (rm.end() - i))
                    pos = rm.end()
                else:
                    out.append("'")
                    pos = i + 1
            else:
                j = i + 1
                while j < n:
                    c = text[j]
                    if c == "\\":
                        j += 2
                        continue
                    if c == "'":
                        j += 1
                        break
                    if c == "\n":
                        break
                    j += 1
                out.append(" " * (j - i))
                pos = j
        elif tok == "`":
            if is_js:
                out.append(" ")
                pos = consume_template_body(i + 1)
            elif is_go:
                end = text.find("`", i + 1)
                end = n if end == -1 else end + 1
                out.append(_mask_newlines_only(text[i:end]))
                pos = end
            elif is_php:
                j = i + 1
                while j < n:
                    c = text[j]
                    if c == "\\":
                        j += 2
                        continue
                    if c == "`":
                        j += 1
                        break
                    if c == "\n":
                        break
                    j += 1
                out.append(" " * (j - i))
                pos = j
            else:
                out.append("`")
                pos = i + 1
        elif tok == "{":
            if tpl_depths:
                tpl_depths[-1] += 1
            out.append("{")
            pos = i + 1
        elif tok == "}":
            if tpl_depths:
                if tpl_depths[-1] == 0:
                    tpl_depths.pop()
                    out.append(" ")
                    pos = consume_template_body(i + 1)
                else:
                    tpl_depths[-1] -= 1
                    out.append("}")
                    pos = i + 1
            else:
                out.append("}")
                pos = i + 1
        elif tok == "/":
            # JS/TS lone '/' — check if it starts a regex literal
            if is_js and _can_start_js_regex(out):
                end = _scan_js_regex(text, i)
                if end is not None:
                    out.append(" " * (end - i))
                    pos = end
                    continue
            out.append("/")
            pos = i + 1
        else:
            out.append(tok)
            pos = i + len(tok)

    return "".join(out)


def _match_estimated_opener(stripped_line: str, lang: str) -> str | None:
    """Return function name if stripped_line is a function opener ending in '{', else None."""
    s = stripped_line.strip()
    if not s.endswith("{"):
        return None

    # 1. JS / TS arrow functions & assigned function expressions
    if lang in ("JavaScript", "TypeScript"):
        if "=>" in s:
            m = _ARROW_ASSIGN_RE.match(s)
            if m and m.group(1) not in _CONTROL_KEYWORDS:
                return m.group(1)
            m = _ARROW_PROP_RE.match(s)
            if m and m.group(1) not in _CONTROL_KEYWORDS:
                return m.group(1)
            # Anonymous callbacks like `items.map(x => {` are intentionally ignored.
            return None
        m = _FUNC_ASSIGN_RE.match(s)
        if m and m.group(1) not in _CONTROL_KEYWORDS:
            return m.group(1)

    # 2. Explicit `function name(` (JS / TS / PHP)
    if lang in ("JavaScript", "TypeScript", "PHP") and "function" in s:
        m = _JS_PHP_FUNC_RE.match(s)
        if m and m.group(1) not in _CONTROL_KEYWORDS:
            return m.group(1)

    # 3. Go / Swift `func`
    if lang == "Go" and s.startswith("func"):
        m = _GO_METHOD_RE.match(s)
        if m:
            return f"{m.group(1)}.{m.group(2)}"
        m = _GO_SWIFT_FUNC_RE.match(s)
        if m:
            return m.group(1)
        return None
    if lang == "Swift" and "func" in s:
        m = _GO_SWIFT_FUNC_RE.match(s)
        if m:
            return m.group(1)

    # 4. Rust `fn`
    if lang == "Rust":
        if "fn" in s:
            m = _RUST_FN_RE.match(s)
            if m:
                return m.group(1)
        return None

    # 5. Kotlin `fun`
    if lang == "Kotlin" and "fun" in s:
        m = _KOTLIN_FUN_RE.match(s)
        if m:
            recv, name = m.group(1), m.group(2)
            return f"{recv}.{name}" if recv else name

    # 6. General `name(...) {` (Java, C#, C/C++, JS/TS class methods, Swift init, etc.)
    if "(" not in s:
        return None
    m = _GENERAL_FUNC_RE.match(s)
    if not m:
        return None
    prefix, name = m.group(1), m.group(2)
    base_name = name.rsplit("::", 1)[-1].lstrip("~")
    if base_name in _CONTROL_KEYWORDS:
        return None
    # Reject stray single `:` in prefix (e.g. labels or ternary); allow `::` (C++ scope).
    if ":" in prefix.replace("::", ""):
        return None
    prefix_words = re.findall(r"[A-Za-z_]\w*", prefix)
    if any(w in _PREFIX_FORBIDDEN for w in prefix_words):
        return None
    return name


def _analyze_estimated(text: str, lang: str) -> list[list[Any]]:
    stripped = _strip_comments_and_strings(text, lang)
    lines = stripped.splitlines()
    n = len(lines)
    rows: list[list[Any]] = []
    i = 0

    while i < n:
        name = _match_estimated_opener(lines[i], lang)
        if name is None:
            i += 1
            continue

        start_idx = i
        # Find the matching '}' starting from the opening '{' on start_idx.
        depth = 0
        end_idx = n - 1
        j = start_idx
        while j < n:
            ln = lines[j]
            depth += ln.count("{") - ln.count("}")
            if depth <= 0:
                end_idx = j
                break
            j += 1

        length = end_idx - start_idx + 1
        # Score tokens inside the function body (starting at the opener's '{').
        first_line = lines[start_idx]
        brace_pos = first_line.rfind("{")
        body_first = first_line[brace_pos + 1:] if brace_pos >= 0 else ""
        if end_idx == start_idx:
            body_text = body_first
        else:
            body_text = "\n".join([body_first, *lines[start_idx + 1 : end_idx + 1]])
        score = 1 + len(_EST_SCORE_RE.findall(body_text))
        rows.append([name, start_idx + 1, length, score, False])
        # Flat scan: skip nested openers until after the outer function's closing '}'.
        i = end_idx + 1

    rows.sort(key=lambda r: (-r[3], -r[2], r[1], r[0]))
    return rows


# ----------------------------------------------------------------------------- Analyzer entry

def _analyze_file(path: str, text: str) -> list[list[Any]]:
    entry = LANGS.get(Path(path).suffix.lower())
    if not entry:
        return []
    lang = entry[0]
    if lang == "Python":
        return _analyze_python(text)
    if lang in ESTIMATED_LANGUAGES:
        return _analyze_estimated(text, lang)
    return []


def analyze(ctx: ScanContext) -> dict[str, Any]:
    per_file = ctx.per_file(NAME, VERSION, _analyze_file, languages=SUPPORTED_LANGUAGES)

    all_functions: list[list[Any]] = []
    files_summary: dict[str, list[int]] = {}
    over_50 = 0
    over_10 = 0

    for path in sorted(per_file.keys()):
        rows = per_file[path]
        if not rows:
            continue
        count = len(rows)
        max_len = 0
        max_score = 0
        sum_score = 0
        for r in rows:
            name, line, length, score, exact = r[0], int(r[1]), int(r[2]), int(r[3]), bool(r[4])
            if length > max_len:
                max_len = length
            if score > max_score:
                max_score = score
            sum_score += score
            if length > 50:
                over_50 += 1
            if score > 10:
                over_10 += 1
            all_functions.append([path, name, line, length, score, exact])
        files_summary[path] = [count, max_len, max_score, sum_score]

    all_functions.sort(key=lambda f: (-f[4], -f[3], f[0], f[2], f[1]))
    return {
        "functions": all_functions[:200],
        "files": files_summary,
        "totals": {
            "functions": len(all_functions),
            "over_50_lines": over_50,
            "over_10_score": over_10,
        },
    }
