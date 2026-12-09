"""Live session counters and the dynamic progress line."""

from __future__ import annotations

import sys
import threading
import time

BAR_WIDTH = 24


def _clock(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class Progress:
    """Shared queue totals: grows when spidering finds URLs, shrinks on done."""

    def __init__(self, silent: bool = False, stream=None):
        self.silent = silent
        self.stream = stream or sys.stderr
        self._lock = threading.Lock()
        self.started = time.monotonic()
        self.done = 0
        self.failed = 0
        self.ok = 0
        self.queued = 0
        self.in_flight = 0
        self.added_by_spider = 0
        self.last_line_len = 0

    # ---- queue -------------------------------------------------------
    def seed(self, count: int) -> None:
        with self._lock:
            self.queued = count
        self.draw()

    def push(self, count: int = 1, spider: bool = False) -> None:
        with self._lock:
            self.queued += count
            if spider:
                self.added_by_spider += count
        self.draw()

    def start_task(self) -> None:
        with self._lock:
            self.in_flight += 1
        self.draw()

    def finish_task(self, ok: bool) -> None:
        with self._lock:
            self.queued = max(0, self.queued - 1)
            self.in_flight = max(0, self.in_flight - 1)
            self.done += 1
            if ok:
                self.ok += 1
            else:
                self.failed += 1
        self.draw()

    # ---- numbers -----------------------------------------------------
    def snapshot(self) -> dict:
        with self._lock:
            elapsed = time.monotonic() - self.started
            total = self.done + self.queued + self.in_flight
            percent = 100.0 if total == 0 else self.done * 100.0 / total
            rate = self.done / elapsed if elapsed > 0 else 0.0
            remaining = self.queued + self.in_flight
            eta = remaining / rate if rate > 0 else None
            return {
                "done": self.done,
                "queued": self.queued,
                "in_flight": self.in_flight,
                "total": total,
                "ok": self.ok,
                "failed": self.failed,
                "spider_added": self.added_by_spider,
                "percent": percent,
                "elapsed": elapsed,
                "rate": rate,
                "eta": eta,
            }

    def line(self) -> str:
        s = self.snapshot()
        filled = int(round(BAR_WIDTH * s["percent"] / 100.0))
        bar = "#" * filled + "-" * (BAR_WIDTH - filled)
        eta = _clock(s["eta"]) if s["eta"] is not None else "--:--"
        # Ordered by importance; parts are dropped to fit the terminal width.
        parts = [
            f"[{bar}] {s['percent']:5.1f}%",
            f"done {s['done']}/{s['total']}",
            f"queue {s['queued']}",
            f"left ~{eta}",
            f"{s['rate']:.2f}/s",
            f"active {s['in_flight']}",
            f"ok {s['ok']}",
            f"fail {s['failed']}",
            f"+spider {s['spider_added']}",
            f"elapsed {_clock(s['elapsed'])}",
        ]
        width = self.width()
        shown = list(parts)
        while len("  ".join(shown)) > width and len(shown) > 1:
            shown.pop()
        return "  ".join(shown)

    def draw(self) -> None:
        if self.silent:
            return
        text = self.line()
        pad = " " * max(0, self.last_line_len - len(text))
        try:
            self.stream.write("\r" + text + pad)
            self.stream.flush()
        except (ValueError, OSError):
            return
        self.last_line_len = len(text)

    def width(self) -> int:
        try:
            import shutil
            return max(40, shutil.get_terminal_size((100, 20)).columns - 1)
        except Exception:
            return 100

    def clear(self) -> None:
        if self.silent:
            return
        try:
            self.stream.write("\r" + " " * self.last_line_len + "\r")
            self.stream.flush()
        except (ValueError, OSError):
            pass


class Ticker:
    """Redraws the progress line on a timer so it keeps moving while idle."""

    def __init__(self, progress: Progress, interval: float = 0.3):
        self.progress = progress
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def __enter__(self) -> "Ticker":
        if not self.progress.silent:
            self._thread = threading.Thread(target=self._run, daemon=True)
            try:
                self._thread.start()
            except RuntimeError:  # host without thread support
                self._thread = None
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self.progress.draw()
