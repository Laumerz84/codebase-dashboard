"""Known-numbers check for the secrets analyzer (CONTRACTS 6.6, R38, W13)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from make_fixture import commit, new_repo, write

from codestats import analyzers, store
from codestats.analyzers import secrets as secrets_mod
from codestats.context import ScanContext
from codestats.scanner import scan

FIVE_MIB = 5 * 1024 * 1024


def _make_values() -> dict[str, str]:
    """Build synthetic secrets dynamically so this test file contains no literal matches."""
    return {
        "aws": "AKIA" + "0123456789ABCDEF",
        "aws_json": "AKIA" + "FEDCBA9876543210",
        "pem": "-----BEGIN " + "RSA PRIVATE KEY-----",
        "gh": "ghp_" + "a1b2c3d4e5" * 4,
        "slack": "xoxb-" + "1234567890-abcdef",
        "api": "sk-" + "AbCdEf1234567890XyZw99",
        "pw_code": "MyReal" + "Pass987654",
        "pw_env": "TopSecret" + "EnvValue99",
        "pw_plain": "NonGit" + "RealSecret88",
        "slack_yaml": "xoxp-" + "9988776655-zxywv",
        "untracked_aws": "AKIA" + "1111222233334444",
        "skipdir_aws": "AKIA" + "5555666677778888",
        "bin_aws": "AKIA" + "9999000011112222",
    }


def _mask(val: str) -> str:
    return f"{val[:4]}\u2026({len(val)})"


def run(eq, tmp: Path) -> None:
    vals = _make_values()
    now = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)

    # ---- 1. Git repository fixture
    repo = new_repo(tmp / "sec-git")

    creds_lines = [
        f'aws_id = "{vals["aws"]}"',
        f'key_hdr = "{vals["pem"]}"',
        f'github_token = "{vals["gh"]}"',          # specific pattern wins; no duplicate Password finding
        f'slack_tok = "{vals["slack"]}"',
        f'openai_key = "{vals["api"]}"',
        f'password = "{vals["pw_code"]}"',
    ]
    write(repo / "src" / "creds.py", "\n".join(creds_lines) + "\n")

    safe_lines = [
        'pkg = "flask-sqlalchemy-migrations"',     # boundary guard on sk- (W13-10)
        'job = "task-runner-configuration-long"',  # boundary guard on sk-
        f'not_aws_1 = "PREFIX{vals["aws"]}"',      # leading boundary on AKIA
        f'not_aws_2 = "{vals["aws"]}EXTRA"',       # trailing boundary on AKIA
        'password = "my_EXAMPLE_value_123"',       # case-insensitive exclude: example
        'secret = "xxxxxxxxxxxx_secret"',          # exclude: xxxx
        'token = "your_token_value_here"',         # exclude: your
        'passwd = "please_changeme_now"',          # exclude: changeme
        'api_key = "<insert-key-here>"',           # exclude: <
        'api_key = "{template_value_123}"',        # exclude: {
        'api_key = "$MY_ENV_SECRET_KEY"',          # exclude: $
        'password = "aaaaaaaaaaaa"',               # exclude: single repeated char
        'password = "short12345"',                 # under 12 chars
    ]
    write(repo / "src" / "safe.py", "\n".join(safe_lines) + "\n")

    write(repo / ".env", f'secret = "{vals["pw_env"]}"\n')
    write(repo / "backend" / ".env.prod", "PORT=8080\n")
    write(repo / ".env.example", "PORT=8080\n")
    write(repo / ".env.sample", "PORT=8080\n")
    write(repo / "config.json", json.dumps({"aws": vals["aws_json"]}) + "\n")
    write(repo / "dist" / "bundle.js", f'const k = "{vals["skipdir_aws"]}";\n')
    write(repo / "bin_data" / "blob.bin", b"\x00\x01\x02" + vals["bin_aws"].encode("ascii"))

    # Big blobs: one > 5 MiB later deleted, one > 5 MiB kept, one == 5 MiB (not over)
    size_1 = FIVE_MIB + 100
    size_2 = FIVE_MIB + 500
    write(repo / "assets" / "large1.bin", b"A" * size_1)
    write(repo / "assets" / "exact5mb.bin", b"B" * FIVE_MIB)
    commit(repo, "c1 add files and large1", when=now - timedelta(days=2))

    (repo / "assets" / "large1.bin").unlink()
    write(repo / "assets" / "large2.bin", b"C" * size_2)
    commit(repo, "c2 replace large1 with large2", when=now - timedelta(days=1))

    # Untracked file must NOT be scanned in a git repository
    write(repo / "untracked.txt", f'{vals["untracked_aws"]}\n')

    core = scan(repo)
    ctx = ScanContext(repo, core, [])
    summary = analyzers.run_all(ctx)
    eq("secrets: run_all ok", summary["secrets"]["ok"], True)

    saved_env = store.load_json(ctx.cid, "secrets")
    data = saved_env["data"] if isinstance(saved_env, dict) else {}

    expected_git_findings = sorted(
        [
            [".env", 0, "Tracked .env file", ""],
            [".env", 1, "Password or key in code", _mask(vals["pw_env"])],
            ["backend/.env.prod", 0, "Tracked .env file", ""],
            ["config.json", 1, "AWS access key", _mask(vals["aws_json"])],
            ["src/creds.py", 1, "AWS access key", _mask(vals["aws"])],
            ["src/creds.py", 2, "Private key", _mask(vals["pem"])],
            ["src/creds.py", 3, "GitHub token", _mask(vals["gh"])],
            ["src/creds.py", 4, "Slack token", _mask(vals["slack"])],
            ["src/creds.py", 5, "API key", _mask(vals["api"])],
            ["src/creds.py", 6, "Password or key in code", _mask(vals["pw_code"])],
        ],
        key=lambda r: (r[0], r[1], r[2]),
    )
    eq("secrets: git findings", data.get("findings"), expected_git_findings)
    eq(
        "secrets: git big_blobs",
        data.get("big_blobs"),
        [["assets/large2.bin", size_2], ["assets/large1.bin", size_1]],
    )

    # Raw secret values must NEVER appear anywhere in saved JSON files (PLAN rule 11)
    cache_dir = store.data_dir() / "cache" / ctx.cid
    raw_texts = []
    for name in ("secrets.json", "perfile-secrets.json"):
        p = cache_dir / name
        if p.is_file():
            raw_texts.append(p.read_text(encoding="utf-8", errors="replace"))
    combined = "\n".join(raw_texts)
    leaked = [k for k, v in vals.items() if v in combined]
    eq("secrets: no raw secret in saved json", leaked, [])

    # Warm re-run produces identical results
    ctx2 = ScanContext(repo, core, [])
    warm = secrets_mod.analyze(ctx2)
    eq("secrets: warm run matches cold", warm, data)

    # Editing a tracked file invalidates per-file cache and reports the new secret
    extra_aws = "AKIA" + "ABCD1234EFGH5678"
    write(repo / "src" / "safe.py", "\n".join(safe_lines + [f'new_key = "{extra_aws}"']) + "\n")
    ctx3 = ScanContext(repo, scan(repo), [])
    after_edit = secrets_mod.analyze(ctx3)
    eq(
        "secrets: cache invalidates on edit",
        ["src/safe.py", len(safe_lines) + 1, "AWS access key", _mask(extra_aws)] in after_edit["findings"],
        True,
    )
    eq("secrets: edited count incremented by 1", len(after_edit["findings"]), len(expected_git_findings) + 1)

    # Empty git repository (0 commits)
    empty_repo = new_repo(tmp / "sec-empty-git")
    empty_core = scan(empty_repo)
    empty_res = secrets_mod.analyze(ScanContext(empty_repo, empty_core, []))
    eq("secrets: empty git findings", empty_res.get("findings"), [])
    eq("secrets: empty git big_blobs", empty_res.get("big_blobs"), [])

    # ---- 2. Non-git folder fixture
    plain = tmp / "sec-plain"
    write(plain / "app.py", f'secret = "{vals["pw_plain"]}"\n')
    write(plain / "config.yaml", f'slack: "{vals["slack_yaml"]}"\n')
    write(plain / ".env", "PORT=8080\n")  # non-git: not flagged as Tracked .env file
    write(plain / ".hidden" / "leak.py", f'k = "{vals["untracked_aws"]}"\n')
    write(plain / "node_modules" / "pkg" / "index.js", f'const k = "{vals["skipdir_aws"]}";\n')

    plain_core = scan(plain)
    plain_ctx = ScanContext(plain, plain_core, [])
    plain_res = secrets_mod.analyze(plain_ctx)
    expected_plain_findings = [
        ["app.py", 1, "Password or key in code", _mask(vals["pw_plain"])],
        ["config.yaml", 1, "Slack token", _mask(vals["slack_yaml"])],
    ]
    eq("secrets: plain findings", plain_res.get("findings"), expected_plain_findings)
    eq("secrets: plain big_blobs", plain_res.get("big_blobs"), None)

    # ---- 3. 200-finding cap and deterministic ordering
    cap_dir = tmp / "sec-cap"
    many_lines = [f'k{i} = "AKIA' + f'{i:016d}"' for i in range(210)]
    write(cap_dir / "many.txt", "\n".join(many_lines) + "\n")
    cap_res = secrets_mod.analyze(ScanContext(cap_dir, scan(cap_dir), []))
    eq("secrets: findings capped at 200", len(cap_res.get("findings", [])), 200)
    eq("secrets: cap keeps first 200 in line order", [r[1] for r in cap_res["findings"][:3]], [1, 2, 3])
    eq("secrets: cap ends at line 200", cap_res["findings"][-1][1], 200)

