#!/usr/bin/env python3
"""jarvis-app - Jarvis (and Elmer) as a desktop app: chat, and every tool as a form.

  jarvis-app              open the window (starts the local server; closing the window stops it)
  jarvis-app --browser    open in the normal browser instead of a window
  jarvis-app --serve      only run the server (prints its address)

One Jarvis at a time: opening it again brings the open window to the front. If a server is already running
(`--serve` or `--browser`), the window uses it and leaves it running when you close the window. The window
remembers its size, place and zoom. Ctrl+R / F5 reload, Alt+Left / Alt+Right back and forward, Ctrl+= / Ctrl+- /
Ctrl+0 zoom.

The app changes nothing about how Jarvis works: the chat and every tool still run inside the Jarvis container
(`docker exec jarvis-assistant ai …`), through the same allow-list, argument checks and bridge confirmations as
`ai` in a terminal. The server listens on 127.0.0.1 only, on a random port, and every request must carry the
secret it put in the page, so other programs and web pages can't use it.

JARVIS_AI_CMD overrides the command that reaches Jarvis (for testing), e.g. "python3 assistant.py".
JARVIS_APP_PORT picks the port (default 8788, or a free one when that's taken; a fixed port keeps the page's
settings, such as light or dark, between launches).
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
import urllib.request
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
APP_ID = "jarvis-app"                                 # desktop file, Wayland app id, X11 WM_CLASS (StartupWMClass)
WIN_APP_ID = "Jarvis.App"                             # Windows taskbar identity (make-shortcuts.ps1 uses the same)
PORT = 8788                                           # 8787 is Surplus, 8790 the news provider
FOCUS = None                                          # set by the window: brings it to the front (second launch)


def _state_file() -> Path:
    """Where a running Jarvis app leaves its address and secret, so a second launch can find it (owner-only)."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", HOME)) / "Jarvis"
    else:
        rt = os.environ.get("XDG_RUNTIME_DIR")
        base = Path(rt) if rt and os.path.isdir(rt) else HOME / ".local" / "state" / "jarvis"
    return base / "jarvis-app.json"


def _claim(url: str):
    f = _state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump({"pid": os.getpid(), "url": url, "token": TOKEN}, fh)


def _release():
    f = _state_file()
    try:
        if json.loads(f.read_text()).get("pid") == os.getpid():
            f.unlink()
    except (OSError, ValueError):
        pass


def _running() -> dict | None:
    """The Jarvis app that's already running: asks it to come to the front. None when there isn't one."""
    try:
        st = json.loads(_state_file().read_text())
        if sys.platform == "win32":                   # let it take the foreground (we have it: we were just opened)
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(int(st["pid"]))
        req = urllib.request.Request(st["url"] + "api/focus", method="POST", headers={
            "X-Jarvis-Token": st["token"], "Content-Type": "application/json"},
            data=json.dumps({"activation": os.environ.get("XDG_ACTIVATION_TOKEN", "")}).encode())
        with urllib.request.urlopen(req, timeout=3) as r:
            return dict(st, **json.loads(r.read()))
    except Exception:  # noqa: BLE001 - no file, stale file, or it stopped: start a new one
        return None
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
        if path == "/api/focus":                        # a second launch: show the open window instead
            if FOCUS:
                FOCUS(str(d.get("activation") or ""))
            return self._json({"window": FOCUS is not None})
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


def serve(port: int = PORT) -> ThreadingHTTPServer:
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:                                   # taken (another program): any free port
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _data_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", HOME)) / "Jarvis"
    return Path(os.environ.get("XDG_DATA_HOME", HOME / ".local" / "share")) / "jarvis" / "app"


def window(url: str) -> int:
    """Its own window (Qt's web view, like the Adobo apps); -1 when PySide6 with Qt WebEngine isn't there."""
    global FOCUS
    try:
        from PySide6.QtCore import QObject, QSettings, Qt, QTimer, QUrl, Signal
        from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWidgets import QApplication, QMainWindow
    except ImportError:
        return -1
    if sys.platform == "win32":                       # its own taskbar button and icon, not Python's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(WIN_APP_ID)
        except Exception:  # noqa: BLE001
            pass
    # argv[0] becomes the X11 WM_CLASS name, so the taskbar groups the window with jarvis-app.desktop
    app = QApplication.instance() or QApplication([APP_ID])
    app.setApplicationName("Jarvis")
    app.setOrganizationName("Jarvis")
    app.setDesktopFileName(APP_ID)                    # Wayland app id
    icon = QIcon(str(STATIC / "jarvis.svg"))
    icon.addFile(str(STATIC / "icons" / "jarvis-256.png"))
    app.setWindowIcon(icon)
    home = QUrl(url)

    def ours(u: QUrl) -> bool:
        return (u.host(), u.port()) == (home.host(), home.port())

    class Page(QWebEnginePage):
        def acceptNavigationRequest(self, u, kind, main_frame):        # noqa: N802
            if main_frame and u.scheme() in ("http", "https") and not ours(u):
                QDesktopServices.openUrl(u)          # other sites: the normal browser
                return False
            return super().acceptNavigationRequest(u, kind, main_frame)

        def createWindow(self, _kind):                 # noqa: N802  target=_blank links
            return Outside(self.profile(), self)

    class Outside(QWebEnginePage):
        """A link meant for a new window: Jarvis' own pages load here, anything else in the browser."""
        def acceptNavigationRequest(self, u, kind, main_frame):        # noqa: N802
            view.load(u) if ours(u) else QDesktopServices.openUrl(u)
            self.deleteLater()
            return False

    store = _data_dir()                              # page settings (light/dark) kept between launches
    profile = QWebEngineProfile("jarvis", app)
    profile.setPersistentStoragePath(str(store))
    profile.setCachePath(str(store / "cache"))
    profile.downloadRequested.connect(lambda dl: dl.accept())          # saved to your Downloads folder

    win = QMainWindow()
    view = QWebEngineView(win)
    view.setPage(Page(profile, view))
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
    for keys, act in ((("Ctrl+R", "F5"), view.reload), (("Alt+Left",), view.back), (("Alt+Right",), view.forward),
                      (("Ctrl+=", "Ctrl++"), lambda: zoom(view.zoomFactor() + 0.1)),
                      (("Ctrl+-",), lambda: zoom(view.zoomFactor() - 0.1)), (("Ctrl+0",), lambda: zoom(1.0))):
        for k in keys:
            QShortcut(QKeySequence(k), win, act)

    class Raiser(QObject):
        ask = Signal(str)                            # from the server's thread to the window's

    def bring_to_front(activation: str):
        win.setWindowState((win.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive)
        if activation and app.platformName().startswith("wayland"):
            # Wayland only lets a window take focus with a token from the launcher; Qt uses it when a window maps
            os.environ["XDG_ACTIVATION_TOKEN"] = activation
            win.hide()
        win.show()
        win.raise_()
        win.activateWindow()
    raiser = Raiser()
    raiser.ask.connect(bring_to_front)
    FOCUS = raiser.ask.emit

    app.aboutToQuit.connect(lambda: settings.setValue("window", win.saveGeometry()))
    win.show()
    view.load(home)
    shot = os.environ.get("JARVIS_WINDOW_SHOT")       # for checking the window: save what it shows, then close
    if shot:
        view.loadFinished.connect(lambda ok: QTimer.singleShot(3000, lambda: (win.grab().save(shot), app.quit())))
    code = app.exec()
    FOCUS = None
    return code


def _wait(seconds: float = 3600 * 24 * 365):
    try:
        while True:
            time.sleep(min(seconds, 3600))
    except KeyboardInterrupt:
        pass


def main():
    args = sys.argv[1:]
    if args and args[0] in ("-h", "--help"):
        print(__doc__.strip())
        return
    other = _running()
    if other:
        if other.get("window") or "--serve" in args:  # its window is now in front (or a server is already up)
            print(f"Jarvis is already open ({other['url']})")
            return
        if "--browser" in args or window(other["url"]) < 0:
            webbrowser.open(other["url"])            # a server is running without a window: use it, leave it running
        return
    srv = serve(int(os.environ.get("JARVIS_APP_PORT", PORT)))
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    _claim(url)
    try:
        if "--serve" in args:
            print(url, flush=True)
            return _wait()
        if "--browser" not in args:
            code = window(url)
            if code >= 0:
                for c in CHATS.values():
                    c.stop()
                srv.shutdown()
                sys.exit(code)
            print("(PySide6 with Qt WebEngine isn't installed, so Jarvis opens in your browser: "
                  "sudo pacman -S pyside6 qt6-webengine for its own window)", file=sys.stderr)
        webbrowser.open(url)
        print(f"Jarvis is at {url} (Ctrl+C here to stop it)")
        _wait()
    finally:
        _release()
        for c in CHATS.values():
            c.stop()


if __name__ == "__main__":
    main()
