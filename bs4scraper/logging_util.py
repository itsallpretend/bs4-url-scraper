"""JSON session log: Logs/{date}_ {time}_log.json"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any


class SessionLog:
    """Append-only error/metadata log, flushed to disk after each event."""

    def __init__(self, log_dir: str | Path = "Logs"):
        self.dir = Path(log_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now()
        self.path = self.dir / f"{stamp:%Y-%m-%d}_ {stamp:%H-%M-%S}_log.json"
        self.started = stamp.isoformat(timespec="seconds")
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {
            "session": {
                "started": self.started,
                "finished": None,
                "log_file": str(self.path),
                "args": {},
            },
            "totals": {"queued": 0, "done": 0, "ok": 0, "failed": 0,
                       "added_by_spider": 0},
            "errors": [],
            "pages": [],
        }
        self.flush()

    def set_args(self, args: dict[str, Any]) -> None:
        with self._lock:
            self._data["session"]["args"] = args
        self.flush()

    def totals(self, **kwargs: int) -> None:
        with self._lock:
            self._data["totals"].update(kwargs)

    def page(self, **meta: Any) -> None:
        with self._lock:
            self._data["pages"].append(meta)
        self.flush()

    def error(self, url: str | None, stage: str, exc: BaseException | str,
              extra: dict[str, Any] | None = None) -> None:
        entry = {
            "at": datetime.now().isoformat(timespec="seconds"),
            "url": url,
            "stage": stage,
            "error": f"{type(exc).__name__}: {exc}" if isinstance(exc, BaseException) else str(exc),
        }
        if extra:
            entry["extra"] = extra
        with self._lock:
            self._data["errors"].append(entry)
        self.flush()

    def _snapshot(self) -> dict[str, Any]:
        data = dict(self._data)
        data["totals"] = dict(self._data["totals"])
        data["pages"] = list(self._data["pages"])
        data["errors"] = list(self._data["errors"])
        return data

    def flush(self) -> None:
        with self._lock:
            payload = json.dumps(self._snapshot(), indent=2, ensure_ascii=False)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(self.path)

    def close(self) -> None:
        self._data["session"]["finished"] = datetime.now().isoformat(
            timespec="seconds")
        self._data["session"]["duration_seconds"] = round(
            time.time() - _ts(self.started), 3)
        self.flush()


def _ts(iso: str) -> float:
    try:
        return datetime.fromisoformat(iso).timestamp()
    except ValueError:
        return time.time()
