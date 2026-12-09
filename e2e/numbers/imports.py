"""Known-numbers checks for codestats.analyzers.imports (CONTRACTS 6.5, R42-R51, W12)."""
from __future__ import annotations

from pathlib import Path

from codestats.analyzers import imports as imports_mod
from codestats.context import ScanContext
from codestats.scanner import scan
from make_fixture import write


def _run_imports(root: Path) -> dict:
    core = scan(root.resolve())
    ctx = ScanContext(root.resolve(), core, [])
    return imports_mod.analyze(ctx)


def run(eq, tmp: Path) -> None:
    # ---- Fixture 1: Python + JS/TS mixed repo exercising resolution, cycles, external, unresolved
    repo = tmp / "py-js-repo"
    write(repo / "pkg" / "__init__.py", "from __future__ import annotations\nCONST = 1\n")
    write(
        repo / "pkg" / "a.py",
        "import os\n"
        "import requests\n"
        "from pkg.b import helper\n"
        "from . import c\n"
        "from .missing import nope, also_nope\n",
    )
    write(
        repo / "pkg" / "b.py",
        "import requests.auth\n"
        "from .a import something\n"
        "from . import CONST\n",
    )
    write(
        repo / "pkg" / "c.py",
        "import pkg.c\n"
        "from ...too_far import x\n",
    )
    write(
        repo / "src" / "app.py",
        "import util\n"
        "from flask.views import MethodView\n",
    )
    write(repo / "src" / "util.py", "x = 1\n")
    write(
        repo / "tests" / "test_app.py",
        "import app\n"
        "from pkg import a\n",
    )
    write(repo / "broken.py", "def broken(\n")
    write(repo / "isolated.py", "y = 42\n")
    write(repo / "style.css", "body { color: red; }\n")
    write(
        repo / "web" / "main.ts",
        '// import "./commented";\n'
        '/* require("./block_commented") */\n'
        'import React from "react";\n'
        'import { btn } from "@ui/kit/button";\n'
        'import { helper } from "./helper.js";\n'
        'import "./side";\n'
        'import { comp } from "./ui";\n'
        'import { missing } from "./nope";\n'
        'import { dup_missing } from "./nope";\n',
    )
    write(
        repo / "web" / "helper.ts",
        'export { comp } from "./ui";\n'
        'const x = require("./side.js");\n'
        'const y = require("react/jsx-runtime");\n',
    )
    write(repo / "web" / "side.js", "export const z = 1;\n")
    write(
        repo / "web" / "ui" / "index.tsx",
        'import { main } from "../main";\n'
        'export const comp = main;\n',
    )

    res = _run_imports(repo)
    expected_edges = [
        ["pkg/a.py", "pkg/b.py"],
        ["pkg/a.py", "pkg/c.py"],
        ["pkg/b.py", "pkg/__init__.py"],
        ["pkg/b.py", "pkg/a.py"],
        ["src/app.py", "src/util.py"],
        ["tests/test_app.py", "pkg/a.py"],
        ["tests/test_app.py", "src/app.py"],
        ["web/helper.ts", "web/side.js"],
        ["web/helper.ts", "web/ui/index.tsx"],
        ["web/main.ts", "web/helper.ts"],
        ["web/main.ts", "web/side.js"],
        ["web/main.ts", "web/ui/index.tsx"],
        ["web/ui/index.tsx", "web/main.ts"],
    ]
    expected_nodes = [
        ["pkg/a.py", 2, 2],
        ["web/ui/index.tsx", 2, 1],
        ["web/side.js", 2, 0],
        ["web/main.ts", 1, 3],
        ["pkg/b.py", 1, 2],
        ["web/helper.ts", 1, 2],
        ["src/app.py", 1, 1],
        ["pkg/__init__.py", 1, 0],
        ["pkg/c.py", 1, 0],
        ["src/util.py", 1, 0],
        ["tests/test_app.py", 0, 2],
    ]
    expected_cycles = [
        ["web/helper.ts", "web/main.ts", "web/ui/index.tsx"],
        ["pkg/a.py", "pkg/b.py"],
    ]
    expected_external = [
        ["react", 2],
        ["requests", 2],
        ["@ui/kit", 1],
        ["flask", 1],
    ]
    eq("imports edges", res["edges"], expected_edges)
    eq("imports nodes", res["nodes"], expected_nodes)
    eq("imports cycles", res["cycles"], expected_cycles)
    eq("imports external", res["external"], expected_external)
    eq("imports unresolved", res["unresolved"], 3)

    # Warm run uses per_file cache and produces identical output
    res_warm = _run_imports(repo)
    eq("imports warm equals cold", res_warm, res)

    # ---- Fixture 2: nested top-package parent resolution + cache picks up newly added target file
    nested = tmp / "nested-pkg"
    write(nested / "packages" / "mylib" / "__init__.py", "")
    write(nested / "packages" / "mylib" / "sub" / "__init__.py", "")
    write(nested / "packages" / "mylib" / "sub" / "x.py", "from mylib.y import f\n")
    res_before = _run_imports(nested)
    eq("imports nested before target exists", res_before["edges"], [])
    eq("imports nested external before target", res_before["external"], [["mylib", 1]])

    write(nested / "packages" / "mylib" / "y.py", "def f():\n    return 1\n")
    res_after = _run_imports(nested)
    eq(
        "imports nested resolves after target added",
        res_after["edges"],
        [["packages/mylib/sub/x.py", "packages/mylib/y.py"]],
    )
    eq("imports nested external empty after target", res_after["external"], [])

    # ---- Fixture 3: empty repo (no imports)
    empty = tmp / "empty-repo"
    write(empty / "only.py", "x = 1\n")
    res_empty = _run_imports(empty)
    eq(
        "imports empty result",
        res_empty,
        {"nodes": [], "edges": [], "cycles": [], "external": [], "unresolved": 0},
    )
