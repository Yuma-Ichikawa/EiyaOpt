"""Desktop application: the Studio in a native window, served from this process only."""

from __future__ import annotations

import base64
import json
import os
import queue
import secrets
import socket
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

LINKS = ("https://", "cursor://", "vscode:")
GUIDES = "https://github.com/Yuma-Ichikawa/EiyaOpt#readme"
PROBLEMS = "https://github.com/Yuma-Ichikawa/EiyaOpt/issues/new/choose"
TYPES = (
    "EiyaOpt (*.eiya;*.xlsx;*.json;*.lp;*.mps;*.txt)",
    "All files (*.*)",
)


def _storage() -> Path:
    from .jobs import home

    path = home() / "studio"
    path.mkdir(exist_ok=True)
    return path


class Store:
    """The work of a person in one file. A browser would keep it under the address of the page,
    and the address of this window changes with every start."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()

    def recall(self) -> str | None:
        try:
            return self.path.read_text(encoding="utf8")
        except (OSError, UnicodeDecodeError):
            return None

    def keep(self, content: str) -> None:
        with self.lock:
            fresh = self.path.with_suffix(".new")
            fresh.write_text(content, encoding="utf8")
            fresh.replace(self.path)  # never half a file, also if the computer stops now

    def setting(self, key: str):
        try:
            return json.loads(self.recall() or "{}")["settings"][key]
        except (ValueError, KeyError, TypeError):
            return None


class Host:
    """What the page asks the desktop to do. It calls these through the local API with the
    session token, because pywebview's own bridge needs eval, which our policy forbids."""

    def __init__(self):
        self.window = None
        self.answers: queue.Queue = queue.Queue()
        self.store = Store(_storage() / "state.json")
        self.recall, self.keep = self.store.recall, self.store.keep

    def save(self, name: str, content: str, encoded: bool = False) -> bool:
        import webview

        target = self.window.create_file_dialog(
            webview.FileDialog.SAVE, save_filename=Path(name).name
        )
        if not target:
            return False
        path = Path(target if isinstance(target, str) else target[0])
        path.write_bytes(base64.b64decode(content) if encoded else content.encode())
        return True

    def open_link(self, url: str) -> bool:
        return url.startswith(LINKS) and webbrowser.open(url)

    def answer(self, value) -> None:
        self.answers.put(value)

    def ask(self, expression: str, timeout: float = 10):
        """Evaluate an expression in the page and wait for the value it posts back."""
        while not self.answers.empty():
            self.answers.get_nowait()
        self.window.run_js(f"window.eiyaopt?.answer({expression})")
        try:
            return self.answers.get(timeout=timeout)
        except queue.Empty:
            return None


def _serve(token: str, host: Host) -> tuple[object, int]:
    import uvicorn

    from .server import create_app

    # Bind first: the port is known and owned before the window asks for it.
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    config = uvicorn.Config(
        create_app(token, shared=False, desktop=host),
        log_level="error",
        access_log=False,
        log_config=None,
    )
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    threading.Thread(target=server.run, args=([listener],), daemon=True).start()
    for _ in range(600):
        if server.started:
            return server, listener.getsockname()[1]
        time.sleep(0.05)
    raise RuntimeError("EiyaOpt could not start its local service")


def _log(text: str):
    from .jobs import home

    (home() / "desktop.log").write_text(text, encoding="utf8")


def main(file: str | None = None, *, probe: str | None = None) -> int:
    """Open the window. With probe, solve a model in it, write a report there and quit."""
    try:
        return _run(file, probe)
    except Exception:
        _log(traceback.format_exc())
        if probe:
            Path(probe).write_text(json.dumps({"ok": False, "error": traceback.format_exc()}))
        raise


def _run(file: str | None, probe: str | None) -> int:
    import webview
    from webview.menu import Menu, MenuAction, MenuSeparator

    token = secrets.token_urlsafe(32)
    host = Host()
    server, port = _serve(token, host)
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.settings["ALLOW_DOWNLOADS"] = True
    window = webview.create_window(
        "EiyaOpt",
        f"http://127.0.0.1:{port}/#token={token}&desktop=1",
        width=1280,
        height=860,
        min_size=(400, 560),
        text_select=True,
        background_color="#f5f5f7",
    )
    host.window = window

    def load(path: str | Path):
        path = Path(path)
        try:
            if path.suffix.lower() == ".xlsx":
                content = base64.b64encode(path.read_bytes()).decode()
            else:
                content = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            content, path = "", path.with_suffix(".txt")
            _log(str(exc))
        window.run_js(
            f"window.eiyaopt.openContent({json.dumps(path.name)}, {json.dumps(content)})"
        )

    def choose():
        chosen = window.create_file_dialog(webview.FileDialog.OPEN, file_types=TYPES)
        if chosen:
            load(chosen[0])

    def press(key: str, shift: bool = False):
        # Menu items reuse the keyboard commands, so both always do the same thing.
        flags = "metaKey:true,ctrlKey:true" + (",shiftKey:true" if shift else "")
        window.run_js(
            f"document.dispatchEvent(new KeyboardEvent('keydown',"
            f"{{key:{json.dumps(key)},{flags},bubbles:true}}))"
        )

    say = (lambda en, ja: ja) if host.store.setting("lang") == "ja" else (lambda en, ja: en)
    menus = [
        Menu(
            say("File", "ファイル"),
            [
                MenuAction(
                    say("New Model", "新しいモデル"),
                    lambda: window.run_js("window.eiyaopt.create()"),
                ),
                MenuAction(say("Open…", "開く…"), choose),
                MenuAction(say("Save As…", "保存…"), lambda: press("s")),
                MenuSeparator(),
                MenuAction(say("Search Commands", "コマンドを検索"), lambda: press("k")),
            ],
        ),
        Menu(
            say("Model", "モデル"),
            [
                MenuAction(say("Solve", "計算する"), lambda: press("Enter")),
                MenuSeparator(),
                MenuAction(say("Undo", "取り消す"), lambda: press("z")),
                MenuAction(say("Redo", "やり直す"), lambda: press("z", True)),
            ],
        ),
        Menu(
            say("Help", "ヘルプ"),
            [
                MenuAction(
                    say("Keyboard Shortcuts", "キーボードショートカット"), lambda: press("/")
                ),
                MenuAction(
                    say("Guides and Examples", "使い方と例"), lambda: webbrowser.open(GUIDES)
                ),
                MenuAction(
                    say("Report a Problem", "問題を報告"), lambda: webbrowser.open(PROBLEMS)
                ),
            ],
        ),
    ]

    def ready():
        window.events.loaded.wait(60)
        for _ in range(200):
            if host.ask("Boolean(window.eiyaopt && document.querySelector('.tile'))", 0.2):
                break
        if probe:
            _probe(host, Path(probe))
        elif file:
            load(file)

    webview.start(
        ready, menu=menus, private_mode=False, storage_path=str(_storage()), debug=False
    )
    server.should_exit = True
    return 0


def _probe(host: Host, report: Path):
    """End-to-end self test used on the packaged applications."""
    out = {"ok": False, "platform": sys.platform, "frozen": bool(getattr(sys, "frozen", False))}
    try:
        source = "max: 45 a + 70 b\nw: 2 a + 5 b <= 100\nl: 3 a + 2 b <= 90\nint a, b"
        host.window.run_js(f"window.eiyaopt.openContent('probe.eiya', {json.dumps(source)})")
        read = "document.querySelector('.hero-value')?.textContent || ''"
        for _ in range(600):
            out["objective"] = host.ask(read)
            if out["objective"] == "1,760":  # numbers count up on the screen
                break
            time.sleep(0.1)
        if out["objective"] != "1,760":
            out["page"] = host.ask("document.body.innerText")[:1500]
        out["title"] = host.ask("document.title")
        out["agent"] = host.ask("navigator.userAgent")
        out["ok"] = out["objective"] == "1,760"
    except Exception as exc:  # noqa: BLE001 - the report must be written in every case
        out["error"] = repr(exc)
    report.write_text(json.dumps(out, ensure_ascii=False), encoding="utf8")
    host.window.destroy()
    # Some webview backends keep a thread alive after the last window has closed.
    threading.Timer(5, os._exit, [0 if out["ok"] else 1]).start()
