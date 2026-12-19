#!/usr/bin/env python3
"""jarvis-app - Jarvis (and Elmer) as a desktop app: chat, and every tool as a form.

  jarvis-app              open the window (starts the local server; closing the window stops it)
  jarvis-app --browser    open in the normal browser instead of a window
  jarvis-app --serve      only run the server (prints its address)

The app changes nothing about how Jarvis works: the chat and every tool still run inside the Jarvis container
(`docker exec jarvis-assistant ai …`), through the same allow-list, argument checks and bridge confirmations as
`ai` in a terminal. The server listens on 127.0.0.1 only, on a random port, and every request must carry the
secret it put in the page, so other programs and web pages can't use it.

JARVIS_AI_CMD overrides the command that reaches Jarvis (for testing), e.g. "python3 assistant.py".
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
HOME = Path.home()
IMAGES = HOME / "Pictures" / "Jarvis"                 # where finance charts and plan images are saved
AI = shlex.split(os.environ.get("JARVIS_AI_CMD", "docker exec -i jarvis-assistant ai"))
POWER = shlex.split(os.environ.get("JARVIS_POWER_CMD", str(HOME / ".local" / "bin" / "ai-power")))
PERSONA = re.compile(r"^[a-z][a-z0-9_-]{0,30}$")
TOKEN = secrets.token_urlsafe(24)
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".svg": "image/svg+xml", ".woff2": "font/woff2", ".png": "image/png", ".txt": "text/plain; charset=utf-8"}


def ai_cmd(persona: str, *args: str) -> list[str]:
    return AI + ([f"@{persona}"] if persona and persona != "jarvis" else []) + list(args)


def run(cmd: list[str], timeout: float = 60) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           env=dict(os.environ, NO_COLOR="1"))
        return p.returncode, (p.stdout or "") + (("\n" + p.stderr) if p.returncode and p.stderr else "")
    except FileNotFoundError:
        return 127, f"can't run {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "timed out"


class Chat:
    """One `ai --jsonl` process per persona: a conversation that stays open between messages."""

    def __init__(self, persona: str):
        self.persona, self.proc, self.lock, self.info = persona, None, threading.Lock(), {}

    def _start(self):
        if self.proc and self.proc.poll() is None:
            return
        self.proc = subprocess.Popen(ai_cmd(self.persona, "--jsonl"), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", bufsize=1,
                                     env=dict(os.environ, NO_COLOR="1"))
        first = self.proc.stdout.readline()
        try:
            ev = json.loads(first)
        except ValueError:
            err = (first + (self.proc.stderr.read() if self.proc.poll() is not None else "")).strip()
            self.proc = None
            raise RuntimeError(err or "Jarvis didn't start")
        self.info = ev

    def request(self, req: dict):
        """Yields the events of one request, ending with "done" (or "error" then "done")."""
        with self.lock:
            try:
                self._start()
                self.proc.stdin.write(json.dumps(req) + "\n")
                self.proc.stdin.flush()
            except (OSError, RuntimeError) as e:
                self.proc = None
                yield {"t": "error", "text": str(e)}
                yield {"t": "done"}
                return
            while True:
                line = self.proc.stdout.readline()
                if not line:                       # the process ended (stopped, or Jarvis was turned off)
                    err = self.proc.stderr.read().strip() if self.proc.poll() is not None else ""
                    self.proc = None
                    yield {"t": "error", "text": err[-600:] or "Jarvis stopped. The conversation was lost; send it again."}
                    yield {"t": "done"}
                    return
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                yield ev
                if ev.get("t") == "done":
                    return

    def stop(self):
        """Stop a reply that's taking too long: the conversation starts over."""
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.kill()


CHATS: dict[str, Chat] = {}
TOOLS_CACHE: dict[str, tuple[float, dict]] = {}


def chat_for(persona: str) -> Chat:
    if persona not in CHATS:
        CHATS[persona] = Chat(persona)
    return CHATS[persona]


class Handler(BaseHTTPRequestHandler):
    server_version = "JarvisApp"

    def log_message(self, fmt, *args):          # quiet; errors still go to stderr
        pass

    # -- safety: only this app's page, on this address --
    def _ours(self) -> bool:
        host = self.headers.get("Host", "")
        port = self.server.server_address[1]
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return False
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
            return False
        return True

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 200_000:
            return {}
        try:
            d = json.loads(self.rfile.read(n) or b"{}")
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}

    def do_GET(self):  # noqa: N802
        if not self._ours():
            return self._send(403, b"forbidden", "text/plain")
        path = self.path.split("?", 1)[0]
        if path == "/":
            html = (STATIC / "index.html").read_text(encoding="utf-8").replace("{{TOKEN}}", TOKEN)
            return self._send(200, html.encode(), TYPES[".html"], {
                "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
                                           "connect-src 'self'; font-src 'self'; frame-ancestors 'none'"})
        if path.startswith("/static/"):
            f = (STATIC / path[len("/static/"):]).resolve()
            if STATIC in f.parents and f.is_file() and f.suffix in TYPES:
                return self._send(200, f.read_bytes(), TYPES[f.suffix])
            return self._send(404, b"not found", "text/plain")
        if path == "/img":
            # a chart or plan image Jarvis made: only PNGs in ~/Pictures/Jarvis
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query).get("p", [""])[0]
            f = Path(q).expanduser().resolve() if q else None
            if f and IMAGES.resolve() in f.parents and f.suffix.lower() == ".png" and f.is_file():
                return self._send(200, f.read_bytes(), "image/png")
            return self._send(404, b"not found", "text/plain")
        self._send(404, b"not found", "text/plain")

    def do_POST(self):  # noqa: N802
        if not self._ours() or self.headers.get("X-Jarvis-Token") != TOKEN:
            return self._send(403, b"forbidden", "text/plain")
        d = self._body()
        persona = str(d.get("persona") or "jarvis").lower()
        if not PERSONA.match(persona):
            return self._json({"error": "bad persona"}, 400)
        path = self.path.split("?", 1)[0]
        if path == "/api/tools":
            hit = TOOLS_CACHE.get(persona)
            if hit and time.time() - hit[0] < 120:
                return self._json(hit[1])
            code, out = run(ai_cmd(persona, "--tools-json"))
            try:
                data = json.loads(out.strip().splitlines()[-1]) if code == 0 else None
            except (ValueError, IndexError):
                data = None
            if not data:
                return self._json({"error": out.strip()[-600:] or "couldn't list the tools"}, 502)
            TOOLS_CACHE[persona] = (time.time(), data)
            return self._json(data)
        if path == "/api/run":
            name = str(d.get("name") or "")
            args = d.get("args") if isinstance(d.get("args"), dict) else {}
            if not re.fullmatch(r"[a-z][a-z0-9_]{1,60}", name):
                return self._json({"ok": False, "output": "bad tool name"}, 400)
            code, out = run(ai_cmd(persona, "--run-tool", name, json.dumps(args)), timeout=900)
            try:
                return self._json(json.loads(out.strip().splitlines()[-1]))
            except (ValueError, IndexError):
                return self._json({"ok": False, "output": out.strip()[-2000:] or "no answer"})
        if path == "/api/say" or path == "/api/op":
            req = {"op": "say", "text": str(d.get("text") or "")[:20000]} if path == "/api/say" else \
                  {"op": str(d.get("op") or "")}
            if req["op"] not in ("say", "reset", "compact", "memory"):
                return self._json({"error": "bad op"}, 400)
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            for ev in chat_for(persona).request(req):
                try:
                    self.wfile.write((json.dumps(ev, ensure_ascii=False) + "\n").encode())
                    self.wfile.flush()
                except OSError:
                    break
            return
        if path == "/api/stop":
            chat_for(persona).stop()
            return self._json({"ok": True})
        if path == "/api/status":
            code, out = run(POWER + ["all", "status"], timeout=20)
            on = code == 0 and "AI: on" in out
            info = chat_for(persona).info
            code2, plist = run(AI + ["--personas"], timeout=20) if on else (1, "")
            names = [p for p in plist.split() if PERSONA.match(p)] if code2 == 0 else []
            return self._json({"on": on, "status": out.strip(), "model": info.get("model"),
                               "personas": ["jarvis"] + [p for p in names if p != "jarvis"]})
        if path == "/api/power":
            want = "on" if d.get("on") else "off"
            code, out = run(POWER + ["all", want], timeout=180)
            for c in CHATS.values():
                c.stop()
            return self._json({"ok": code == 0, "output": out.strip()})
        self._send(404, b"not found", "text/plain")


def serve(port: int = 0) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def window(url: str) -> int:
    """Its own window (Qt's web view, like the Adobo apps); False when PySide6 isn't there."""
    try:
        from PySide6.QtCore import QSettings, QUrl
        from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
        from PySide6.QtWebEngineCore import QWebEnginePage
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWidgets import QApplication, QMainWindow
    except ImportError:
        return -1
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Jarvis")
    app.setOrganizationName("Jarvis")
    app.setDesktopFileName("jarvis-app")
    icon = QIcon(str(STATIC / "jarvis.svg"))
    app.setWindowIcon(icon)
    home = QUrl(url)

    class Page(QWebEnginePage):
        def acceptNavigationRequest(self, u, kind, main_frame):        # noqa: N802
            if main_frame and u.scheme() in ("http", "https") and (u.host(), u.port()) != (home.host(), home.port()):
                QDesktopServices.openUrl(u)          # other sites: the normal browser
                return False
            return super().acceptNavigationRequest(u, kind, main_frame)

    win = QMainWindow()
    view = QWebEngineView(win)
    view.setPage(Page(view))
    win.setCentralWidget(view)
    win.setWindowTitle("Jarvis")
    win.setWindowIcon(icon)
    settings = QSettings("Jarvis", "App")
    if not win.restoreGeometry(settings.value("window") or b""):
        win.resize(1280, 860)
    view.setZoomFactor(float(settings.value("zoom", 1.0)))

    def zoom(z):
        z = min(max(round(z, 2), 0.5), 2.5)
        view.setZoomFactor(z)
        settings.setValue("zoom", z)
    for keys, act in ((("Ctrl+R", "F5"), view.reload), (("Ctrl+=", "Ctrl++"), lambda: zoom(view.zoomFactor() + 0.1)),
                      (("Ctrl+-",), lambda: zoom(view.zoomFactor() - 0.1)), (("Ctrl+0",), lambda: zoom(1.0))):
        for k in keys:
            QShortcut(QKeySequence(k), win, act)
    app.aboutToQuit.connect(lambda: settings.setValue("window", win.saveGeometry()))
    view.load(home)
    win.show()
    return app.exec()


def main():
    args = sys.argv[1:]
    if args and args[0] in ("-h", "--help"):
        print(__doc__.strip())
        return
    port = int(os.environ.get("JARVIS_APP_PORT", "0"))
    srv = serve(port)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    if "--serve" in args:
        print(url, flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return
    if "--browser" not in args:
        code = window(url)
        if code >= 0:
            for c in CHATS.values():
                c.stop()
            sys.exit(code)
        print("(PySide6 with Qt WebEngine isn't installed, so Jarvis opens in your browser: "
              "sudo pacman -S pyside6 qt6-webengine for its own window)", file=sys.stderr)
    webbrowser.open(url)
    print(f"Jarvis is at {url} (Ctrl+C here to stop it)")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
