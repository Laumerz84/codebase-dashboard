"""Known-numbers checks for codestats.analyzers.tangle (CONTRACTS 6.2, R8, W09-7..W09-12).

All expected values are worked out by hand from the declared fixtures below, never from the
code under test.
"""
from __future__ import annotations

from pathlib import Path

from make_fixture import write


def _make_sample_py() -> str:
    # Exact 1-based line numbers verified below:
    #  1..2   plain                       len=2   score=1
    #  4..15  branches                    len=12  score=10  (not over_10_score)
    # 17..27  async_and_match             len=11  score=6
    # 29..30  comps                       len=2   score=5
    # 33..36  Box.method                  len=4   score=2
    # 38..46  outer                       len=9   score=2
    # 40..44  outer.inner                 len=5   score=3
    # 48..56  with_local_class            len=9   score=2
    # 52..55  with_local_class.Local.run  len=4   score=2
    # 58..78  score_eleven                len=21  score=11  (over_10_score)
    lines = [
        "def plain():",                                   # 1
        "    return 1",                                   # 2
        "",                                               # 3
        "def branches(a, b, c, items):",                  # 4
        "    if a and b and c:",                          # 5  (+1 if, +2 and)
        "        return 1",                               # 6
        "    elif a or b:",                               # 7  (+1 elif/if, +1 or)
        "        for x in items:",                        # 8  (+1 for)
        "            while x > 0:",                       # 9  (+1 while)
        "                x -= 1",                         # 10
        "    try:",                                       # 11
        "        y = 1 if a else 2",                      # 12 (+1 IfExp)
        "    except ValueError:",                         # 13 (+1 except)
        "        y = 0",                                  # 14
        "    return y",                                   # 15
        "",                                               # 16
        "async def async_and_match(stream, val):",        # 17
        "    total = 0",                                  # 18
        "    async for item in stream:",                  # 19 (+1 async for)
        "        total += item",                          # 20
        "    match val:",                                 # 21
        "        case 1:",                                # 22 (+1 match_case)
        "            return total",                       # 23
        "        case x if x > 0 and x < 10:",            # 24 (+1 match_case, +1 guard and)
        "            return x",                           # 25
        "        case _:",                                # 26 (+1 match_case)
        "            return 0",                           # 27
        "",                                               # 28
        "def comps(rows):",                               # 29
        "    return [x for row in rows if row for x in row if x > 0]",  # 30 (+2 for, +2 if)
        "",                                               # 31
        "class Box:",                                     # 32
        "    def method(self, v):",                       # 33
        "        if v:",                                  # 34 (+1 if)
        "            return v",                           # 35
        "        return 0",                               # 36
        "",                                               # 37
        "def outer(a):",                                  # 38
        "    if a:",                                      # 39 (+1 if for outer)
        "        def inner(b):",                          # 40
        "            for i in b:",                        # 41 (+1 for inner only)
        "                if i:",                          # 42 (+1 if inner only)
        "                    return i",                   # 43
        "            return 0",                           # 44
        "        return inner([a])",                      # 45
        "    return 0",                                   # 46
        "",                                               # 47
        "def with_local_class(flag):",                    # 48
        "    class Local:",                               # 49
        "        if flag:",                               # 50 (+1 if in outer)
        "            val = 1",                            # 51
        "        def run(self, n):",                      # 52
        "            while n > 0:",                       # 53 (+1 while in Local.run only)
        "                n -= 1",                         # 54
        "            return n",                           # 55
        "    return Local()",                             # 56
        "",                                               # 57
        "def score_eleven(x):",                           # 58
    ]
    for i in range(10):                                   # 59..78 (10 ifs -> score 11, len 21)
        lines.append(f"    if x == {i}:")
        lines.append("        pass")
    return "\n".join(lines) + "\n"


def _make_lengths_py() -> str:
    # exact_50: lines 1..50 (length 50, NOT over_50_lines)
    # len_51:   lines 52..102 (length 51, IS over_50_lines)
    lines = ["def exact_50():"] + ["    x = 1"] * 49
    lines.append("")
    lines += ["def len_51():"] + ["    y = 2"] * 50
    return "\n".join(lines) + "\n"


def _make_app_js() -> str:
    return "\n".join([
        "function compute(x, items) { // if (a) && || ?",  # 1
        "  // fake } and if (x)",                          # 2
        '  const s = "if for while ? }";',                 # 3
        "  const a = x?.b ?? 0;",                          # 4
        "  if (a && x || items) {",                        # 5  (+1 if, +1 &&, +1 ||)
        "    for (let i = 0; i < 3; i++) {",               # 6  (+1 for)
        "      while (i < 1) {",                           # 7  (+1 while)
        "        break;",                                  # 8
        "      }",                                         # 9
        "    }",                                           # 10
        "  } else if (x > 0) {",                           # 11 (+1 if)
        "    function nested(y) {",                        # 12 (nested: skipped, body in compute)
        "      return y ? 1 : 0;",                         # 13 (+1 ?)
        "    }",                                           # 14
        "    return nested(x);",                           # 15
        "  }",                                             # 16
        "  try {",                                         # 17
        "    return 1;",                                   # 18
        "  } catch (e) {",                                 # 19 (+1 catch)
        "    return 0;",                                   # 20
        "  }",                                             # 21
        "}",                                               # 22  -> compute: len=22, score=9
        "",                                                # 23
        "const pick = (a, b) => {",                        # 24
        "  return a ? a : b;",                             # 25 (+1 ?)
        "};",                                              # 26  -> pick: len=3, score=2
        "",                                                # 27
        "items.map(x => {",                                # 28 (anonymous callback: ignored)
        "  if (x) return 1;",                              # 29
        "});",                                             # 30
        "",                                                # 31
        "class Widget {",                                  # 32
        "  render(v) {",                                   # 33
        "    if (v) {",                                    # 34 (+1 if)
        "      return 1;",                                 # 35
        "    }",                                           # 36
        "    return 0;",                                   # 37
        "  }",                                             # 38  -> render: len=6, score=2
        "}",                                               # 39
    ]) + "\n"


def _make_types_ts() -> str:
    return "\n".join([
        "export function check(x?: number): boolean {",    # 1
        "  return x ? true : false;",                      # 2 (+1 ?)
        "}",                                               # 3 -> check: len=3, score=2
    ]) + "\n"


def _make_srv_go() -> str:
    return "\n".join([
        "package srv",                                     # 1
        "func (s *Server) Handle(x int) int {",            # 2
        "  switch x {",                                    # 3
        "  case 1:",                                       # 4 (+1 case)
        "    return 1",                                    # 5
        "  case 2:",                                       # 6 (+1 case)
        "    return 2",                                    # 7
        "  }",                                             # 8
        "  return 0",                                      # 9
        "}",                                               # 10 -> Server.Handle: len=9, score=3
        "func helper() {",                                 # 11
        "  return",                                        # 12
        "}",                                               # 13 -> helper: len=3, score=1
    ]) + "\n"


def _make_lib_rs() -> str:
    return "\n".join([
        "pub fn parse<'a>(s: &'a str) -> i32 {",           # 1
        "  let ch = '}';",                                 # 2 (char literal ignored)
        "  if s.len() > 0 && ch == '}' {",                 # 3 (+1 if, +1 &&)
        "    return 1;",                                   # 4
        "  }",                                             # 5
        "  0",                                             # 6
        "}",                                               # 7 -> parse: len=7, score=3
    ]) + "\n"


def _make_calc_kt() -> str:
    return "\n".join([
        "fun eval(x: Int?): Int {",                        # 1
        "  val v = x ?: 0",                                # 2 (Elvis ?: excluded)
        "  if (v > 0) return v",                           # 3 (+1 if)
        "  return 0",                                      # 4
        "}",                                               # 5 -> eval: len=5, score=2
    ]) + "\n"


def _make_extra_php() -> str:
    return "\n".join([
        "<?php",                                           # 1
        "public function run($x) {",                       # 2
        "  if ($x > 0) {",                                 # 3 (+1 if)
        "    return 1;",                                   # 4
        "  }",                                             # 5
        "  return 0;",                                     # 6
        "}",                                               # 7 -> run: len=6, score=2
        "?>",                                              # 8
        "<?php",                                           # 9
        "function unclosed($a) {",                         # 10
        "  if ($a) {",                                     # 11 (+1 if)
        "    return 1;",                                   # 12
        "  }",                                             # 13 -> unclosed: len=4 (EOF), score=2
    ]) + "\n"


def run(eq, tmp: Path) -> None:
    from codestats.analyzers import tangle
    from codestats.context import ScanContext, load_per_file
    from codestats.scanner import scan

    # ---- 1. Main multi-language fixture
    proj = tmp / "proj"
    write(proj / "src" / "sample.py", _make_sample_py())
    write(proj / "src" / "lengths.py", _make_lengths_py())
    write(proj / "src" / "broken.py", "def bad_syntax(:\n    pass\n")
    write(proj / "src" / "constants.py", "A = 1\nB = 2\n")
    write(proj / "src" / "style.css", "body { color: red; }\n")
    write(proj / "src" / "app.js", _make_app_js())
    write(proj / "src" / "types.ts", _make_types_ts())
    write(proj / "src" / "srv.go", _make_srv_go())
    write(proj / "src" / "lib.rs", _make_lib_rs())
    write(proj / "src" / "calc.kt", _make_calc_kt())
    write(proj / "src" / "extra.php", _make_extra_php())

    core = scan(proj)
    ctx = ScanContext(proj, core, [])
    data = tangle.analyze(ctx)

    expected_funcs = [
        # Sorted by (-score, -length, path, line, name)
        ["src/sample.py", "score_eleven", 58, 21, 11, True],
        ["src/sample.py", "branches", 4, 12, 10, True],
        ["src/app.js", "compute", 1, 22, 9, False],
        ["src/sample.py", "async_and_match", 17, 11, 6, True],
        ["src/sample.py", "comps", 29, 2, 5, True],
        ["src/srv.go", "Server.Handle", 2, 9, 3, False],
        ["src/lib.rs", "parse", 1, 7, 3, False],
        ["src/sample.py", "outer.inner", 40, 5, 3, True],
        ["src/sample.py", "outer", 38, 9, 2, True],
        ["src/sample.py", "with_local_class", 48, 9, 2, True],
        ["src/app.js", "render", 33, 6, 2, False],
        ["src/extra.php", "run", 2, 6, 2, False],
        ["src/calc.kt", "eval", 1, 5, 2, False],
        ["src/extra.php", "unclosed", 10, 4, 2, False],
        ["src/sample.py", "Box.method", 33, 4, 2, True],
        ["src/sample.py", "with_local_class.Local.run", 52, 4, 2, True],
        ["src/app.js", "pick", 24, 3, 2, False],
        ["src/types.ts", "check", 1, 3, 2, False],
        ["src/lengths.py", "len_51", 52, 51, 1, True],
        ["src/lengths.py", "exact_50", 1, 50, 1, True],
        ["src/srv.go", "helper", 11, 3, 1, False],
        ["src/sample.py", "plain", 1, 2, 1, True],
    ]

    eq("tangle NAME", tangle.NAME, "tangle")
    eq("tangle VERSION", tangle.VERSION, 1)
    eq("tangle functions list exact", data["functions"], expected_funcs)
    eq(
        "tangle totals",
        data["totals"],
        {"functions": 22, "over_50_lines": 1, "over_10_score": 1},
    )
    eq(
        "tangle files summary",
        data["files"],
        {
            "src/sample.py": [10, 21, 11, 44],
            "src/lengths.py": [2, 51, 1, 2],
            "src/app.js": [3, 22, 9, 13],
            "src/types.ts": [1, 3, 2, 2],
            "src/srv.go": [2, 9, 3, 4],
            "src/lib.rs": [1, 7, 3, 3],
            "src/calc.kt": [1, 5, 2, 2],
            "src/extra.php": [2, 6, 2, 4],
        },
    )
    eq("tangle broken.py omitted from files", "src/broken.py" in data["files"], False)
    eq("tangle constants.py omitted from files", "src/constants.py" in data["files"], False)
    eq("tangle style.css omitted from files", "src/style.css" in data["files"], False)

    # Verify R8 perfile-tangle.json shape via load_per_file
    pf = load_per_file(ctx.cid, "tangle", version=1)
    eq("tangle perfile sample.py count", len(pf.get("src/sample.py", [])), 10)
    eq(
        "tangle perfile types.ts row shape",
        pf.get("src/types.ts"),
        [["check", 1, 3, 2, False]],
    )
    eq("tangle perfile broken.py cached empty", pf.get("src/broken.py"), [])

    # ---- 2. Top-200 cap while totals and perfile keep all 210 functions
    many = tmp / "many"
    many_lines: list[str] = []
    for i in range(210):
        many_lines.append(f"def f_{i:03d}():")
        if i == 205:
            # Make f_205 have score 2 so it ranks first
            many_lines.append("    if True:")
            many_lines.append("        return 1")
        many_lines.append("    return 0")
    write(many / "many.py", "\n".join(many_lines) + "\n")
    core_many = scan(many)
    ctx_many = ScanContext(many, core_many, [])
    data_many = tangle.analyze(ctx_many)

    eq("tangle cap at 200", len(data_many["functions"]), 200)
    eq("tangle cap top function", data_many["functions"][0][1], "f_205")
    eq("tangle cap tie-break second", data_many["functions"][1][1], "f_000")
    eq("tangle cap totals has all 210", data_many["totals"]["functions"], 210)
    eq("tangle cap files has all 210", data_many["files"]["many.py"][0], 210)
    pf_many = load_per_file(ctx_many.cid, "tangle", version=1)
    eq("tangle cap perfile has all 210", len(pf_many.get("many.py", [])), 210)

    # ---- 3. Zero-function repo
    empty = tmp / "empty"
    write(empty / "only_vars.py", "X = 1\n")
    core_empty = scan(empty)
    ctx_empty = ScanContext(empty, core_empty, [])
    data_empty = tangle.analyze(ctx_empty)
    eq(
        "tangle empty repo",
        data_empty,
        {
            "functions": [],
            "files": {},
            "totals": {"functions": 0, "over_50_lines": 0, "over_10_score": 0},
        },
    )
