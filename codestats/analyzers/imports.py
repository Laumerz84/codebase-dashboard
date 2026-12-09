"""Import graph, cycle detection, and external dependency analyzer (CONTRACTS 6.5, R42-R51).

Approved rules (R0b, W12-6..W12-10):
- Edges: internal edges between code-language files in ctx.core["files"], deduplicated,
  self-edges (a -> a) excluded, sorted by (from, to).
- Nodes: only files participating in >= 1 internal edge (imported_by + imports > 0),
  each [path, imported_by, imports], sorted by (-imported_by, -imports, path).
- Cycles: Tarjan strongly connected components (iterative) of size >= 2; paths inside each
  group sorted alphabetically; groups sorted by (-len(group), group[0]), capped at 50.
- External: top-level package of non-relative Python imports not resolved inside the codebase
  (excluding __future__ and sys.stdlib_module_names) plus JS/TS bare specifiers (pkg or
  @scope/pkg), counted once per importing file, sorted by (-files_using_it, module), capped at 50.
- Unresolved: count of unique (file, specifier) relative Python/JS/TS imports that fail to
  resolve to any file in ctx.core["files"].
- Python resolution: ast.parse (silently skipping SyntaxError/ValueError); `from a.b import c`
  and `from . import c` try submodule `a/b/c.py` or `a/b/c/__init__.py` before falling back to
  `a/b.py` / `a/b/__init__.py`; non-relative search roots are repo root "", parent of the
  importing file's top package, importing file's directory, and "src" (if present).
- JS/TS resolution: strips // and /* */ comments while preserving string/template literals;
  matches `import/export ... from "..."`, side-effect `import "..."`, and `require("...")`;
  relative paths try exact match, TS `.js`/`.jsx` -> `.ts`/`.tsx` fallback,
  `.js .mjs .cjs .jsx .ts .tsx`, and `/index.*` in that order.
"""
from __future__ import annotations

import ast
import posixpath
import re
import sys
from collections import defaultdict
from typing import Any

from codestats.context import ScanContext

NAME = "imports"
VERSION = 1

_STDLIB: frozenset[str] = frozenset(sys.stdlib_module_names) | {"__future__"}
_PY_EXTS = (".py", ".pyw")
_JS_EXTS = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx")
_TS_FALLBACKS: dict[str, tuple[str, ...]] = {
    ".js": (".ts", ".tsx"),
    ".jsx": (".tsx", ".ts"),
}
_ANALYZED_LANGUAGES = ("Python", "JavaScript", "TypeScript")

# Strip // and /* */ comments while keeping string and template literals intact.
_JS_STRIP_RE = re.compile(
    r"""'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`|//[^\n]*|/\*[\s\S]*?\*/"""
)
_JS_FROM_RE = re.compile(
    r"""\b(?:import|export)(?:\s+type\b)?"""
    r"""(?:\s*\*(?:\s+as\s+[\w$]+)?|\s*\{[^;{}]*\}|\s+[\w$]+(?:\s*,\s*(?:\*\s+as\s+[\w$]+|\{[^;{}]*\}))?)"""
    r"""\s*from\s*["']([^"'\n]+)["']"""
)
_JS_SIDE_RE = re.compile(r"""\bimport\s*["']([^"'\n]+)["']""")
_JS_REQ_RE = re.compile(r"""(?<![.\w$])require\s*\(\s*["']([^"'\n]+)["']\s*\)""")


def _strip_js_comments(text: str) -> str:
    def _repl(m: re.Match[str]) -> str:
        s = m.group(0)
        if s.startswith("//") or s.startswith("/*"):
            return " "
        return s

    return _JS_STRIP_RE.sub(_repl, text)


def _extract_python(text: str) -> dict[str, Any]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return {"kind": "py", "imports": [], "froms": []}

    imports: list[str] = []
    froms: list[list[Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name:
                    imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            names = [alias.name for alias in node.names if alias.name]
            froms.append([int(node.level or 0), node.module, names])
    return {"kind": "py", "imports": imports, "froms": froms}


def _extract_js(text: str) -> dict[str, Any]:
    cleaned = _strip_js_comments(text)
    specs: list[str] = []
    for pat in (_JS_FROM_RE, _JS_SIDE_RE, _JS_REQ_RE):
        for m in pat.finditer(cleaned):
            spec = m.group(1).strip()
            if spec:
                specs.append(spec)
    return {"kind": "js", "specs": specs}


def _extract_file(path: str, text: str) -> dict[str, Any]:
    low = path.lower()
    if low.endswith(_PY_EXTS):
        return _extract_python(text)
    return _extract_js(text)


def _resolve_py_parts(parts: list[str], code_files: set[str]) -> str | None:
    if not parts:
        return None
    rel = "/".join(parts)
    for ext in _PY_EXTS:
        cand = rel + ext
        if cand in code_files:
            return cand
    init = f"{rel}/__init__.py"
    if init in code_files:
        return init
    return None


def _py_search_roots(file_path: str, code_files: set[str], has_src: bool) -> list[str]:
    file_dir = posixpath.dirname(file_path)
    roots: list[str] = [""]

    # Walk up while directory has __init__.py to find parent of the importing file's top package.
    cur = file_dir
    top_pkg_parent: str | None = None
    while cur:
        if f"{cur}/__init__.py" in code_files:
            top_pkg_parent = posixpath.dirname(cur)
            cur = top_pkg_parent
        else:
            break
    if top_pkg_parent is not None and top_pkg_parent not in roots:
        roots.append(top_pkg_parent)
    if file_dir and file_dir not in roots:
        roots.append(file_dir)
    if has_src and "src" not in roots:
        roots.append("src")
    return roots


def _resolve_py_abs(dotted: str, search_roots: list[str], code_files: set[str]) -> str | None:
    mod_parts = [p for p in dotted.split(".") if p]
    if not mod_parts:
        return None
    for root in search_roots:
        prefix = root.split("/") if root else []
        target = _resolve_py_parts(prefix + mod_parts, code_files)
        if target is not None:
            return target
    return None


def _resolve_js_rel(file_dir: str, raw_spec: str, code_files: set[str]) -> str | None:
    clean = raw_spec.split("?", 1)[0].split("#", 1)[0]
    if not clean:
        return None
    joined = posixpath.normpath(posixpath.join(file_dir, clean) if file_dir else clean)
    if joined == ".." or joined.startswith("../"):
        return None
    base = "" if joined == "." else joined

    if base and base in code_files:
        return base

    # TypeScript ESM fallback: "./foo.js" -> "./foo.ts" / "./foo.tsx"
    for src_ext, fallbacks in _TS_FALLBACKS.items():
        if base.endswith(src_ext):
            stem = base[: -len(src_ext)]
            for fb in fallbacks:
                cand = stem + fb
                if cand in code_files:
                    return cand

    if base:
        for ext in _JS_EXTS:
            cand = base + ext
            if cand in code_files:
                return cand

    for ext in _JS_EXTS:
        cand = f"{base}/index{ext}" if base else f"index{ext}"
        if cand in code_files:
            return cand
    return None


def _js_bare_package(spec: str) -> str | None:
    clean = spec.split("?", 1)[0].split("#", 1)[0].strip()
    if not clean or clean.startswith("/") or "://" in clean or clean.startswith("data:"):
        return None
    if clean.startswith("@"):
        parts = clean.split("/")
        if len(parts) >= 2 and parts[1]:
            return f"{parts[0]}/{parts[1]}"
        return parts[0]
    return clean.split("/")[0]


def _find_cycles(adj: dict[str, list[str]]) -> list[list[str]]:
    """Iterative Tarjan SCCs of size >= 2, sorted by (-len, first_path), max 50."""
    index_counter = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    cycles: list[list[str]] = []

    for start in sorted(adj):
        if start in indices:
            continue
        indices[start] = lowlink[start] = index_counter
        index_counter += 1
        stack.append(start)
        on_stack.add(start)
        call_stack: list[list[Any]] = [[start, 0]]

        while call_stack:
            v, idx = call_stack[-1]
            nbrs = adj.get(v, ())
            if idx < len(nbrs):
                call_stack[-1][1] = idx + 1
                w = nbrs[idx]
                if w not in indices:
                    indices[w] = lowlink[w] = index_counter
                    index_counter += 1
                    stack.append(w)
                    on_stack.add(w)
                    call_stack.append([w, 0])
                elif w in on_stack:
                    if indices[w] < lowlink[v]:
                        lowlink[v] = indices[w]
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    if lowlink[v] < lowlink[parent]:
                        lowlink[parent] = lowlink[v]
                if lowlink[v] == indices[v]:
                    comp: list[str] = []
                    while True:
                        w = stack.pop()
                        on_stack.remove(w)
                        comp.append(w)
                        if w == v:
                            break
                    if len(comp) >= 2:
                        comp.sort()
                        cycles.append(comp)

    cycles.sort(key=lambda c: (-len(c), c[0]))
    return cycles[:50]


def analyze(ctx: ScanContext) -> dict[str, Any]:
    """Analyze internal imports, cycles, external packages, and unresolved relative imports."""
    code_files: set[str] = set()
    for entry in ctx.core.get("files") or []:
        if isinstance(entry, (list, tuple)) and entry:
            code_files.add(str(entry[0]).replace("\\", "/"))

    if not code_files:
        return {"nodes": [], "edges": [], "cycles": [], "external": [], "unresolved": 0}

    extracted = ctx.per_file(NAME, VERSION, _extract_file, languages=_ANALYZED_LANGUAGES)
    has_src = any(p.startswith("src/") for p in code_files)

    edge_set: set[tuple[str, str]] = set()
    ext_files: dict[str, set[str]] = defaultdict(set)
    unresolved: set[tuple[str, str]] = set()

    def _add_edge(src: str, dst: str) -> None:
        if dst != src:
            edge_set.add((src, dst))

    for file_path in sorted(extracted):
        if file_path not in code_files:
            continue
        info = extracted[file_path]
        if not isinstance(info, dict):
            continue
        kind = info.get("kind")

        if kind == "py":
            search_roots = _py_search_roots(file_path, code_files, has_src)
            file_dir = posixpath.dirname(file_path)
            dir_parts = file_dir.split("/") if file_dir else []

            for mod in info.get("imports") or []:
                if not isinstance(mod, str) or not mod:
                    continue
                target = _resolve_py_abs(mod, search_roots, code_files)
                if target is not None:
                    _add_edge(file_path, target)
                else:
                    top = mod.split(".", 1)[0]
                    if top and top not in _STDLIB:
                        ext_files[top].add(file_path)

            for item in info.get("froms") or []:
                if not isinstance(item, (list, tuple)) or len(item) != 3:
                    continue
                level, module, names = int(item[0]), item[1], item[2]
                if not isinstance(names, (list, tuple)):
                    continue

                if level > 0:
                    up = level - 1
                    dots = "." * level
                    if up > len(dir_parts):
                        if module:
                            unresolved.add((file_path, f"{dots}{module}"))
                        elif names:
                            for n in names:
                                unresolved.add((file_path, dots if n == "*" else f"{dots}{n}"))
                        else:
                            unresolved.add((file_path, dots))
                        continue

                    base_parts = dir_parts[: len(dir_parts) - up] if up else list(dir_parts)
                    if module:
                        mod_parts = base_parts + [p for p in str(module).split(".") if p]
                        mod_target = _resolve_py_parts(mod_parts, code_files)
                        resolved_any = False
                        failed_names: list[str] = []
                        for n in names:
                            target = None
                            if n != "*":
                                target = _resolve_py_parts(mod_parts + [n], code_files)
                            if target is None:
                                target = mod_target
                            if target is not None:
                                resolved_any = True
                                _add_edge(file_path, target)
                            else:
                                failed_names.append(n)
                        if not resolved_any:
                            unresolved.add((file_path, f"{dots}{module}"))
                        else:
                            for n in failed_names:
                                unresolved.add((file_path, f"{dots}{module}.{n}"))
                    else:
                        base_init = (
                            f"{'/'.join(base_parts)}/__init__.py"
                            if base_parts and f"{'/'.join(base_parts)}/__init__.py" in code_files
                            else None
                        )
                        for n in names:
                            target = None
                            if n != "*":
                                target = _resolve_py_parts(base_parts + [n], code_files)
                            if target is None:
                                target = base_init
                            if target is not None:
                                _add_edge(file_path, target)
                            else:
                                unresolved.add((file_path, dots if n == "*" else f"{dots}{n}"))
                else:
                    if not module:
                        continue
                    mod_str = str(module)
                    mod_target = _resolve_py_abs(mod_str, search_roots, code_files)
                    resolved_any = False
                    for n in names:
                        target = None
                        if n != "*":
                            target = _resolve_py_abs(f"{mod_str}.{n}", search_roots, code_files)
                        if target is None:
                            target = mod_target
                        if target is not None:
                            resolved_any = True
                            _add_edge(file_path, target)
                    if not resolved_any:
                        top = mod_str.split(".", 1)[0]
                        if top and top not in _STDLIB:
                            ext_files[top].add(file_path)

        elif kind == "js":
            file_dir = posixpath.dirname(file_path)
            for spec in info.get("specs") or []:
                if not isinstance(spec, str) or not spec:
                    continue
                if spec in (".", "..") or spec.startswith("./") or spec.startswith("../"):
                    target = _resolve_js_rel(file_dir, spec, code_files)
                    if target is not None:
                        _add_edge(file_path, target)
                    else:
                        unresolved.add((file_path, spec))
                else:
                    pkg = _js_bare_package(spec)
                    if pkg:
                        ext_files[pkg].add(file_path)

    edges = [[u, v] for u, v in sorted(edge_set)]

    in_deg: dict[str, int] = defaultdict(int)
    out_deg: dict[str, int] = defaultdict(int)
    adj: dict[str, list[str]] = defaultdict(list)
    for u, v in edge_set:
        out_deg[u] += 1
        in_deg[v] += 1
        adj[u].append(v)
        adj.setdefault(v, [])
    for v in adj:
        adj[v].sort()

    connected = set(in_deg) | set(out_deg)
    nodes = [
        [p, in_deg[p], out_deg[p]]
        for p in sorted(connected, key=lambda p: (-in_deg[p], -out_deg[p], p))
    ]
    cycles = _find_cycles(adj)
    external = [
        [mod, len(files)]
        for mod, files in sorted(ext_files.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:50]
    ]

    return {
        "nodes": nodes,
        "edges": edges,
        "cycles": cycles,
        "external": external,
        "unresolved": len(unresolved),
    }
