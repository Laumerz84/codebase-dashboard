"""Shared test harness helpers for e2e checks (standard library only).

Provides:
  Server(port, data_dir, env=None)       context manager running dashboard.py on 127.0.0.1:<port>
  get(port, path, headers=None)          -> (status, headers_lower_dict, text)  [no redirects, no proxy]
  post(port, path, fields, headers=None) -> (status, text)                      [sends X-Codestats: 1]
  register(port, folder)                 -> cid
  wait_idle(port, timeout=600)           -> None
  check(label, ok, detail="")            -> bool
  finish()                               -> exit code (0 or 1)
  fake_env(gh_dir, login, agy_dir)       -> env dict for CODESTATS_GH / CODESTATS_AGY
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

E2E_DIR = Path(__file__).resolve().parent
REPO = E2E_DIR.parent

_passed = 0
_fails = 0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _python_exe() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        cand = exe.with_name("python.exe")
        if cand.exists():
            return str(cand)
    return str(exe)


def get(
    port: int,
    path: str,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> tuple[int, dict[str, str], str]:
    """HTTP GET against 127.0.0.1:<port>. Does not follow redirects or raise on 4xx/5xx."""
    if not path.startswith("/"):
        path = "/" + path
    url = f"http://127.0.0.1:{int(port)}{path}"
    req = urllib.request.Request(url, method="GET")
    if headers:
        for k, v in headers.items():
            if v is not None:
                req.add_header(k, v)
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, hdrs, body
    except urllib.error.HTTPError as err:
        hdrs = {k.lower(): v for k, v in err.headers.items()}
        try:
            body = err.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        return err.code, hdrs, body


def post(
    port: int,
    path: str,
    fields: dict | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> tuple[int, str]:
    """HTTP POST (form-encoded) against 127.0.0.1:<port> with X-Codestats: 1 by default."""
    if not path.startswith("/"):
        path = "/" + path
    url = f"http://127.0.0.1:{int(port)}{path}"
    data = urllib.parse.urlencode(fields or {}, doseq=True).encode("utf-8")
    hdrs: dict[str, str] = {
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Codestats": "1",
    }
    if headers:
        for k, v in headers.items():
            # Case-insensitive override or removal (v is None removes the default header).
            for existing in list(hdrs):
                if existing.lower() == k.lower():
                    del hdrs[existing]
            if v is not None:
                hdrs[k] = v
    req = urllib.request.Request(url, data=data, method="POST")
    for k, v in hdrs.items():
        req.add_header(k, v)
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        try:
            body = err.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        return err.code, body


def fake_env(
    gh_dir: str | Path | None = None,
    login: str = "alice",
    agy_dir: str | Path | None = None,
) -> dict[str, str]:
    """Return environment overrides wiring CODESTATS_GH and/or CODESTATS_AGY to the fakes."""
    py = _python_exe()
    out: dict[str, str] = {}
    if gh_dir is not None:
        out["CODESTATS_GH"] = json.dumps([py, str(E2E_DIR / "fake_gh.py")])
        out["FAKE_GH_DIR"] = str(gh_dir)
        out["FAKE_GH_LOGIN"] = str(login)
    if agy_dir is not None:
        out["CODESTATS_AGY"] = json.dumps([py, str(E2E_DIR / "fake_agy.py")])
        out["FAKE_AGY_DIR"] = str(agy_dir)
    return out


class Server:
    """Context manager that runs dashboard.py on a test port with an isolated CODESTATS_DATA folder."""

    def __init__(
        self,
        port: int,
        data_dir: str | Path,
        env: dict[str, str] | None = None,
        startup_timeout: float = 20.0,
    ) -> None:
        self.port = int(port)
        if self.port < 8791:
            raise ValueError(f"test server port must be >= 8791 (8765 is live), got {self.port}")
        self.data_dir = Path(data_dir)
        self.env = dict(env) if env else {}
        self.startup_timeout = float(startup_timeout)
        self.proc: subprocess.Popen | None = None
        self._log_file = None

    def _read_log(self) -> str:
        if not self._log_file:
            return ""
        try:
            self._log_file.flush()
            self._log_file.seek(0)
            return self._log_file.read().decode("utf-8", errors="replace")[-4000:]
        except Exception:
            return ""

    def __enter__(self) -> "Server":
        self.data_dir.mkdir(parents=True, exist_ok=True)
        child_env = dict(os.environ)
        # R16 isolation defaults: never touch live data, Claude projects, real gh, or real agy.
        child_env["CODESTATS_CLAUDE_PROJECTS"] = str(self.data_dir / "_empty_claude_projects")
        child_env["CODESTATS_GH"] = json.dumps(["codestats-no-such-command"])
        child_env["CODESTATS_AGY"] = json.dumps(["codestats-no-such-command"])
        for k, v in self.env.items():
            if v is None:
                child_env.pop(k, None)
            else:
                child_env[k] = str(v)
        # Always enforce temp data dir and dry-open mode.
        child_env["CODESTATS_DATA"] = str(self.data_dir)
        child_env["CODESTATS_DRY_OPEN"] = "1"

        self._log_file = tempfile.TemporaryFile(mode="w+b")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(
            [_python_exe(), str(REPO / "dashboard.py"), "--port", str(self.port), "--no-browser"],
            cwd=str(REPO),
            env=child_env,
            stdout=self._log_file,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )

        deadline = time.monotonic() + self.startup_timeout
        last_err = ""
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                log = self._read_log()
                self.close()
                raise RuntimeError(
                    f"dashboard.py exited early with code {self.proc.returncode if self.proc else '?'}:\n{log}"
                )
            try:
                status, _, _ = get(self.port, "/api/status", timeout=1.0)
                if status in (200, 404):
                    return self
            except Exception as ex:
                last_err = str(ex)
            time.sleep(0.1)
        log = self._read_log()
        self.close()
        raise TimeoutError(f"dashboard.py did not start on port {self.port} ({last_err})\n{log}")

    def close(self) -> None:
        if self.proc is not None:
            try:
                if self.proc.poll() is None:
                    self.proc.terminate()
                    try:
                        self.proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self.proc.kill()
                        self.proc.wait(timeout=5)
            except Exception:
                pass
            self.proc = None
        if self._log_file is not None:
            try:
                self._log_file.close()
            except Exception:
                pass
            self._log_file = None

    def __exit__(self, *exc) -> None:
        self.close()


def register(port: int, folder: str | Path) -> str:
    """Register a folder via GET /scan?path=... and return its codebase id (cid)."""
    q = urllib.parse.quote(str(folder), safe="")
    status, headers, body = get(port, f"/scan?path={q}")
    loc = headers.get("location", "")
    if status != 302 or not loc.startswith("/c/"):
        raise RuntimeError(f"register({folder!r}) failed: status={status} location={loc!r} body={body[:200]!r}")
    cid = loc[3:].split("?", 1)[0].split("/", 1)[0].strip()
    if not cid:
        raise RuntimeError(f"register({folder!r}) returned empty cid from location={loc!r}")
    return cid


def wait_idle(port: int, timeout: float = 600.0, raise_on_error: bool = False) -> None:
    """Poll /api/status until active == 0, queued == 0, and no job is queued or scanning."""
    deadline = time.monotonic() + float(timeout)
    while time.monotonic() < deadline:
        status, _, text = get(port, "/api/status", timeout=10.0)
        if status == 200:
            data = json.loads(text)
            active = int(data.get("active") or 0)
            queued = int(data.get("queued") or 0)
            jobs = data.get("jobs") or {}
            busy = any(
                isinstance(j, dict) and j.get("state") in ("queued", "scanning")
                for j in jobs.values()
            )
            if active == 0 and queued == 0 and not busy:
                if raise_on_error:
                    errs = [
                        f"{cid}: {j.get('error')}"
                        for cid, j in jobs.items()
                        if isinstance(j, dict) and j.get("state") == "error"
                    ]
                    if errs:
                        raise RuntimeError("scan job failed: " + "; ".join(errs))
                return
        time.sleep(0.25)
    raise TimeoutError(f"server on port {port} did not become idle within {timeout} s")


def check(label: str, ok: bool, detail: str = "") -> bool:
    """Record and print one PASS/FAIL check line."""
    global _passed, _fails
    passed = bool(ok)
    if passed:
        _passed += 1
    else:
        _fails += 1
    suffix = f": {detail}" if detail else ""
    print(f"{'PASS' if passed else 'FAIL'}  {label}{suffix}", flush=True)
    return passed


def finish() -> int:
    """Print summary line and return process exit code (0 = all pass, 1 = failures)."""
    print(f"\n{'ALL PASS' if _fails == 0 else f'{_fails} FAILED'}", flush=True)
    return 1 if _fails else 0
