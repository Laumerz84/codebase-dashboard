"""Minimal Chrome DevTools Protocol client for headless Brave layout checks (stdlib only).

Starts headless Brave with a throwaway profile under <repo>/.tmp/ (never the user's profile),
supports multiple concurrent tabs, light/dark color-scheme emulation, init_js before first paint,
and Promise-awaiting JS evaluation.

Usage (both forms work):
    with cdp.Browser() as b:
        p = b.open(url, 1920, 1080, dark=False, init_js="...")
        val = p.eval("document.title")
        p.close()

    b = cdp.Browser()
    p = b.open(url, 375, 812, dark=True)
    ...
    p.close()
    b.close()
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BROWSERS = [
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
]

_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class WebSocket:
    def __init__(self, url: str) -> None:
        assert url.startswith("ws://"), url
        hostport, _, path = url[5:].partition("/")
        host, _, port = hostport.partition(":")
        self.sock = socket.create_connection((host, int(port or 80)), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            (
                f"GET /{path} HTTP/1.1\r\n"
                f"Host: {hostport}\r\n"
                f"Upgrade: websocket\r\n"
                f"Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                f"Sec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("browser closed the connection during handshake")
            buf += chunk
        if b" 101 " not in buf.split(b"\r\n", 1)[0]:
            raise ConnectionError(buf[:200].decode("latin1"))
        self.buf = buf.split(b"\r\n\r\n", 1)[1]

    def send(self, text: str) -> None:
        data = text.encode("utf-8")
        mask = os.urandom(4)
        n = len(data)
        if n < 126:
            head = bytes([0x81, 0x80 | n])
        elif n < 65536:
            head = bytes([0x81, 0x80 | 126]) + struct.pack(">H", n)
        else:
            head = bytes([0x81, 0x80 | 127]) + struct.pack(">Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data)) if n < 4096 else self._mask(data, mask)
        self.sock.sendall(head + mask + masked)

    @staticmethod
    def _mask(data: bytes, mask: bytes) -> bytes:
        m = (mask * (len(data) // 4 + 1))[:len(data)]
        return (int.from_bytes(data, "big") ^ int.from_bytes(m, "big")).to_bytes(len(data), "big")

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("browser closed the connection")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self, timeout: float = 30.0) -> str:
        self.sock.settimeout(max(0.05, float(timeout)))
        parts = []
        while True:
            b0, b1 = self._read(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            data = self._read(n)
            op = b0 & 0x0F
            if op == 8:
                raise ConnectionError("browser closed the connection")
            if op == 9:  # ping -> pong
                self.sock.sendall(bytes([0x8A, 0x80]) + os.urandom(4))
                continue
            if op in (0, 1, 2):
                parts.append(data)
                if b0 & 0x80:
                    return b"".join(parts).decode("utf-8", "replace")

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


class Browser:
    """Headless Brave with a throwaway profile under .tmp/. Usable with `with` or explicit `close()`."""

    def __init__(self, port: int | None = None, name: str = "check") -> None:
        self.port = int(port) if port is not None else _pick_free_port()
        self.name = name
        self.profile = ROOT / ".tmp" / f"browser-{os.getpid()}-{self.port}"
        self.proc: subprocess.Popen | None = None
        self.ws: WebSocket | None = None
        self.n = 0
        self._loaded_sessions: set[str] = set()

    def _ensure_started(self) -> None:
        if self.ws is not None:
            return
        exe = next((b for b in BROWSERS if Path(b).exists()), None)
        if not exe:
            raise RuntimeError("Brave (or Chrome) was not found")
        shutil.rmtree(self.profile, ignore_errors=True)
        self.profile.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(
            [
                exe,
                "--headless=new",
                f"--remote-debugging-port={self.port}",
                f"--user-data-dir={self.profile}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions",
                "--hide-scrollbars=false",
                "--window-size=1920,1080",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        ws_url = None
        version_url = f"http://127.0.0.1:{self.port}/json/version"
        for _ in range(100):
            if self.proc.poll() is not None:
                break
            try:
                with _NO_PROXY_OPENER.open(version_url, timeout=1.0) as r:
                    ws_url = json.loads(r.read().decode("utf-8"))["webSocketDebuggerUrl"]
                    break
            except Exception:
                time.sleep(0.2)
        if not ws_url:
            rc = self.proc.poll() if self.proc else None
            self.close()
            extra = f" (exited with code {rc})" if rc is not None else ""
            raise RuntimeError(f"headless browser did not start on port {self.port}{extra}")
        self.ws = WebSocket(ws_url)

    def __enter__(self) -> "Browser":
        self._ensure_started()
        return self

    def close(self) -> None:
        if self.ws is not None:
            try:
                self.call("Browser.close", timeout=5.0)
            except Exception:
                pass
            try:
                self.ws.close()
            except Exception:
                pass
            self.ws = None
        if self.proc is not None:
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                try:
                    self.proc.wait(timeout=5)
                except Exception:
                    pass
            except Exception:
                pass
            self.proc = None
        shutil.rmtree(self.profile, ignore_errors=True)

    def __exit__(self, *exc) -> None:
        self.close()

    def _record_event(self, msg: dict) -> None:
        if msg.get("method") == "Page.loadEventFired":
            sid = msg.get("sessionId")
            if sid:
                self._loaded_sessions.add(sid)

    def call(
        self,
        method: str,
        params: dict | None = None,
        session: str | None = None,
        timeout: float = 30.0,
    ) -> dict:
        self._ensure_started()
        assert self.ws is not None
        self.n += 1
        req_id = self.n
        msg: dict = {"id": req_id, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self.ws.send(json.dumps(msg))
        end = time.monotonic() + float(timeout)
        while True:
            rem = end - time.monotonic()
            if rem <= 0:
                raise TimeoutError(method)
            got = json.loads(self.ws.recv(rem))
            if got.get("id") == req_id:
                if "error" in got:
                    raise RuntimeError(f"{method}: {got['error']}")
                return got.get("result") or {}
            self._record_event(got)

    def _wait_load(self, page: "Page", timeout: float = 15.0) -> None:
        assert self.ws is not None
        end = time.monotonic() + float(timeout)
        while time.monotonic() < end:
            if page.session in self._loaded_sessions:
                return
            rem = min(0.2, max(0.05, end - time.monotonic()))
            try:
                got = json.loads(self.ws.recv(rem))
                self._record_event(got)
                if page.session in self._loaded_sessions:
                    return
            except TimeoutError:
                pass
            except socket.timeout:
                pass
            try:
                state = page.eval("document.readyState", timeout=2.0)
                href = page.eval("location.href", timeout=2.0)
                if state == "complete" and href and href != "about:blank":
                    return
            except Exception:
                pass

    def open(
        self,
        url: str,
        width: int,
        height: int,
        dark: bool = False,
        init_js: str = "",
        wait_load: bool = True,
    ) -> "Page":
        """Open a new tab at (width, height), with light/dark prefers-color-scheme and optional init_js."""
        self._ensure_started()
        target = self.call("Target.createTarget", {"url": "about:blank", "newWindow": True})["targetId"]
        session = self.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        p = Page(self, target, session)
        p.call(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": int(width),
                "height": int(height),
                "deviceScaleFactor": 1,
                "mobile": int(width) < 600,
            },
        )
        p.call(
            "Emulation.setEmulatedMedia",
            {
                "features": [
                    {"name": "prefers-color-scheme", "value": "dark" if dark else "light"}
                ]
            },
        )
        p.call("Page.enable")
        if init_js:
            p.call("Page.addScriptToEvaluateOnNewDocument", {"source": init_js})
        self._loaded_sessions.discard(session)
        p.call("Page.navigate", {"url": url})
        if wait_load:
            self._wait_load(p)
        return p

    # Alias matching home-base's cdp.py
    def page(self, url: str, width: int, height: int, init_js: str = "", dark: bool = False) -> "Page":
        return self.open(url, width, height, dark=dark, init_js=init_js)


class Page:
    def __init__(self, browser: Browser, target: str, session: str) -> None:
        self.browser = browser
        self.target = target
        self.session = session
        self._closed = False

    def call(self, method: str, params: dict | None = None, timeout: float = 30.0) -> dict:
        return self.browser.call(method, params, self.session, timeout)

    def eval(self, js: str, timeout: float = 30.0):
        """Evaluate JS expression in the page, awaiting Promises and returning JSON-serializable values."""
        got = self.call(
            "Runtime.evaluate",
            {"expression": js, "returnByValue": True, "awaitPromise": True},
            timeout=timeout,
        )
        if got.get("exceptionDetails"):
            exc = got["exceptionDetails"].get("exception") or {}
            raise RuntimeError(str(exc.get("description") or got["exceptionDetails"]))
        return (got.get("result") or {}).get("value")

    js = eval

    def shot(self, path: str | Path, full: bool = False) -> None:
        got = self.call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": full})
        Path(path).write_bytes(base64.b64decode(got["data"]))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.browser.call("Target.closeTarget", {"targetId": self.target}, timeout=5.0)
        except Exception:
            pass
