"""The threads of a race: starting members, and ending them on time."""

from __future__ import annotations

import atexit
import contextlib
import threading

from .board import Board

_late: list[threading.Thread] = []
# cuOpt and some steps inside HiGHS cannot be interrupted. They end in the background.
_PATIENCE = {"cuopt": 0.2, "neighborhood": 0.5}


@atexit.register
def _settle():
    """Native code must not run while the interpreter takes itself apart."""
    for thread in _late:
        thread.join(timeout=15)


class Crew:
    """Members run in threads of their own. One may fail without ending the race."""

    def __init__(self, board: Board):
        self.board = board
        self.threads: list[threading.Thread] = []
        self.names: list[str] = []

    def launch(self, name: str, target, *args, **kwargs) -> threading.Thread:
        def guarded():
            try:
                target(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - the others go on
                self.board.errors.append(f"{name}: {type(exc).__name__}: {exc}"[:300])

        thread = threading.Thread(target=guarded, daemon=True, name=f"eiyaopt-{name}")
        self.threads.append(thread)
        self.names.append(name)
        thread.start()
        return thread

    def busy(self) -> bool:
        return any(t.is_alive() for t in self.threads)

    def dismiss(self):
        self.board.finish()
        for thread, name in zip(self.threads, self.names, strict=True):
            thread.join(timeout=_PATIENCE.get(name, 10))
            if thread.is_alive():
                _late.append(thread)


@contextlib.contextmanager
def listening(board: Board, cancel):
    """Pass a request to stop on to a member that runs in this thread."""
    done = threading.Event()

    def watch():
        while not done.wait(0.02):
            if cancel is not None and cancel.is_set():
                board.finish()

    threading.Thread(target=watch, daemon=True).start()
    try:
        yield
    finally:
        done.set()
