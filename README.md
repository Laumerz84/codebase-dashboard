# Codebase dashboard

Point it at your project folders and get a fast, local multi-codebase workspace in your browser on `http://127.0.0.1:8765`. Built with standard-library Python 3.14 and plain JavaScript only — nothing to install, nothing downloaded from the web, and zero layout shift in light or dark mode from a `1920px` desktop down to a `375px` phone.

## What it does

Codebase dashboard keeps track of up to 30 folders on this PC and is organized around four everyday jobs:

1. **See what AI agents and sessions are doing right now:** live "Working now" rows poll recent file edits, dirty git trees, worktrees, and Claude Code sessions so you can jump straight into active folders or open a folder in Explorer, Windows Terminal, VS Code, or GitHub.
2. **Finish loose ends before they pile up:** surfaces uncommitted files, unpushed commits, ahead/behind branches, extra worktrees, `TODO` / `FIXME` / `HACK` / `XXX` notes, busy files without matching tests, possible leaked secrets (values never stored), and large git blobs.
3. **Understand old or unfamiliar code fast:** interactive squarified code map, commit-by-commit time-lapse replay, deterministic import graph, tangled-function hotspots, files that frequently change together, repeated code blocks, folder breakdowns, file history pages, and optional plain-English briefings.
4. **Rediscover and reuse your own work:** cross-codebase full-text and symbol search, `Ctrl+K` quick-jump palette, a 52-week daily activity calendar, a parts bin of packages and libraries across projects, code shared between repositories, and optional GitHub-issue team lobbies.

Each scan is cached under the data folder (`history/`, `cache/`, `briefs/`, `lobby/`, `recent.json`, `settings.json`, `visits.json`) so pages answer from saved data in milliseconds while rescans run in a background worker thread.

## The screens

### Global screens

- **Home (`/`)** — summary tiles, live "Working now" panel, loose ends across projects, active shared lobbies, "Rediscover an older project" cards, 52-week activity calendar, and the full codebase table.
- **Day (`/day/<YYYY-MM-DD>`)** — every commit and Claude Code session across all tracked folders on a single calendar date.
- **Search (`/search?q=...&scope=all|<cid>`)** and **`Ctrl+K` quick-jump** — instant jump to codebases, screens, folders, files, functions, commit subjects, briefings, and live text matches.
- **Parts bin (`/parts`)** — Python, Node, Rust, Go, and other dependencies declared across your tracked codebases, showing where each package is already used.
- **Shared code (`/shared`)** — normalized code blocks (`>= 8` lines) that appear in two or more separate codebases, so duplicated helpers can become shared utilities.
- **Lobbies (`/lobbies`)** — overview of all GitHub-backed team lobbies you have joined, active teammates, and unread messages.
- **Settings (`/settings`)** — light/dark theme toggle, briefing mode (`off`, `manual`, or `auto`), Antigravity (`agy`) status, and manual GitHub (`gh`) sign-in check.

### Per-codebase screens (`/c/<cid>`)

- **Overview (`/c/<cid>`)** — health grade (`A`–`D`), plain-English briefing card, key numbers, language breakdown bar, open-in buttons, rescan trigger, and top attention items.
- **Map (`/c/<cid>/map`)** — interactive squarified treemap sized by lines of code and colored by language, recent heat, age, author count, or risk hotspots, with folder zoom and side inspector.
- **Time-lapse (`/c/<cid>/timelapse`)** — play/scrub treemap animation across up to 120 commits showing how folders and files grew or moved over time.
- **Folders (`/c/<cid>/folders`)** — recursive folder table (`?dir=<subpath>`) with line counts, file counts, dominant language, and drill-down links.
- **Activity (`/c/<cid>/activity`)** — commit timeline, monthly/weekly rhythm charts, top authors, most-churned files, and matched Claude Code sessions.
- **Risks (`/c/<cid>/risks`)** — six focused panels: tangled functions, files that change together, busy files without tests, repeated code inside the project, possible secrets & large git objects, and circular import loops.
- **Graph (`/c/<cid>/graph`)** — deterministic folder/package-grouped canvas graph of internal module imports (`Python` and `JS`/`TS`) with bundled edge counts, expandable folders, hub rankings, and import loop highlights.
- **Stats (`/c/<cid>/stats`)** — classic language table, file-type distribution, largest files, and repository totals.
- **Trends (`/c/<cid>/trends`)** and **Compare (`/c/<cid>/compare`)** — scan-over-scan history charts (`30`, `90`, `365`, or `all` days) and side-by-side diff between any two saved scans.
- **Loose ends (`/c/<cid>/loose`)** — dirty working-tree status, unpushed commits, worktrees, and every `TODO` / `FIXME` / `HACK` / `XXX` location with file links.
- **File (`/c/<cid>/file?path=<relpath>`)** — line count, language, imports/importers, co-changing files, tangled functions, test coverage matches, `TODO` lines, and recent commits touching that file.
- **Lobby (`/c/<cid>/lobby`)** — optional shared status board and message feed for collaborators on the same GitHub repository.

## Commands

```powershell
dashboard.cmd                         # start on http://127.0.0.1:8765 and open browser (or open tab if already running)
dashboard.cmd C:\code\my-repo         # start (if needed) and open straight on that folder
python dashboard.py --no-browser      # start the HTTP server without opening a browser tab
python dashboard.py --port 8791       # run on a custom localhost port
pythonw dashboard.py                  # windowless background start (used by App Launcher)
python dashboard.py --scan-all        # silent scheduled rescan of recent.json (writes one line to autoscan.log)
```

Note: `--scan-all` exits immediately and logs `skipped: build in progress` whenever `.build-lock` is present next to `dashboard.py`.

Environment variables for isolated runs and tests:

- `CODESTATS_DATA` — directory for `recent.json`, `history/`, `cache/`, `briefs/`, `lobby/`, `settings.json`, `visits.json`, and `autoscan.log` (defaults to the repo root).
- `CODESTATS_DRY_OPEN=1` — validates `/api/open` targets without spawning Explorer, Terminal, VS Code, or a browser window.
- `CODESTATS_CLAUDE_PROJECTS` — override path for Claude Code session logs.
- `CODESTATS_AGY_BRAIN` — override path for local Antigravity session transcripts used to attribute trailer-less AI commits (`""` disables lookup).
- `CODESTATS_GH` / `CODESTATS_AGY` — override executable paths for `gh` and `agy` (used by the offline test fakes).

## The four checks

All four end-to-end verification suites use temporary `CODESTATS_DATA` folders, test ports (`8791`/`8792`), and offline fakes (`e2e\fake_gh.py`, `e2e\fake_agy.py`) so they never touch a live server on port `8765` or real user data:

```powershell
python e2e\check_numbers.py    # deterministic known-number checks across scanner v2 and all 18 analyzer/service modules
python e2e\check_pages.py      # every HTML & JSON route, < 0.5 s saved-data speed, Host/CSRF guards, and cold vs warm scan benchmark
python e2e\check_layout.py     # headless Brave CDP check: zero layout shift (CLS = 0) and zero horizontal overflow at 1920x1080 & 375x812 in light & dark
python e2e\check_lobby.py      # two-dashboard Alice/Bob shared lobby check: issue reuse, privacy/redaction, HTML escaping, outsider filtering, and clean leave
```

Every check prints `PASS` / `FAIL` lines and finishes with `ALL PASS` (exit code `0`).

## What leaves this PC, and when

By default, **nothing leaves this PC**:

- Pages load **zero external resources** — no web fonts, no CDN scripts or stylesheets, no external images, and no telemetry.
- The HTTP server binds strictly to `127.0.0.1`, checks the `Host` header against DNS-rebinding requests, and requires `X-Codestats: 1` on every state-changing `POST`.
- Secret values matched by the secrets scanner are **never stored on disk or sent anywhere** — only the file path, line number, and rule kind are recorded, and secret-looking text in commit subjects or doc excerpts is replaced with `[removed]`.

External tools run **only** in two opt-in cases:

1. **Briefings (`agy -p`)** — never runs when briefings are set to `off`. Runs only when you click **Write a briefing** (in `manual` or `auto` mode) or during `--scan-all` when briefings are set to `auto` and a codebase's briefing is older than 20 hours with new commits. Sends only a short metadata prompt (redacted `README` / `CLAUDE.md` / `AGENTS.md` headings/opening lines, top-level folder summary, largest file paths, most tangled function names, recent redacted commit subjects, dependency names, and loose-end counts) — never raw source code files or secret values.
2. **Shared lobbies (`gh api`)** — never runs unless you click **Check GitHub sign-in** on Settings or explicitly click **Join lobby** on a codebase with an `origin` remote on `github.com`. Once joined, syncs through a single `Codestats lobby` issue in that GitHub repository roughly once every 2 minutes while active (or on manual refresh/post) and stops all GitHub calls immediately when you click **Leave lobby**.
   - **Shared with repo collaborators:** your GitHub login, current branch name, ahead/behind counts, active worktree branch names, unpushed commit subjects (with secret patterns scrubbed to `[removed]`), dirty-file count (count only), active flag, and messages you explicitly type and post.
   - **Never shared:** source code, uncommitted file names or diffs, local folder paths (`C:\...`), Claude session titles, secret scanner findings, or briefings.
