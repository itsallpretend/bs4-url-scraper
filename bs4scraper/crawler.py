"""Bounded worker pool: max 4 in flight, max 5 waiting, depth-1 spidering."""

from __future__ import annotations

import threading
from collections import deque
from typing import Any, Callable, Iterable

from .fetcher import Fetcher
from .logging_util import SessionLog
from .progress import Progress
from .spider import is_crawlable, normalize, registrable_domain, same_site, seed_key

MAX_WORKERS = 4      # hard limit on parallel processing
MAX_QUEUE = 5        # ceiling on URLs waiting in the queue


class Crawler:
    def __init__(self, spider: bool = False, workers: int = MAX_WORKERS,
                 queue_limit: int = MAX_QUEUE, timeout: float = 20.0,
                 log: SessionLog | None = None,
                 progress: Progress | None = None,
                 fetcher_factory: Callable[[float], Any] | None = None):
        self.spider = spider
        self.workers = max(1, min(int(workers), MAX_WORKERS))
        self.queue_limit = max(1, min(int(queue_limit), MAX_QUEUE))
        self.timeout = timeout
        self.log = log
        self.progress = progress or Progress()
        self.cv = threading.Condition()
        self.pending: deque[tuple[str, str, int]] = deque()   # url, domain, depth
        self.overflow: deque[tuple[str, str, int]] = deque()
        self.seen: set[str] = set()
        self.active = 0
        self._fetchers: dict[int, Fetcher] = {}
        self.records: list[dict[str, Any]] = []
        self._stop = False
        # Swappable so tests can feed pages without a network.
        self.fetcher_factory: Callable[[float], Any] = fetcher_factory or (
            lambda timeout: Fetcher(timeout=timeout))

    # ---- queueing ----------------------------------------------------
    def add(self, url: str, domain: str | None = None, depth: int = 0) -> bool:
        """Queue a URL unless already seen. Returns True when newly added."""
        norm = normalize(url)
        if not norm:
            if self.log:
                self.log.error(url, "enqueue", "not a usable http(s) URL")
            return False
        key = seed_key(norm)
        with self.cv:
            if key in self.seen:
                return False
            self.seen.add(key)
            item = (norm, domain or registrable_domain(norm.split("/")[2]), depth)
            if len(self.pending) < self.queue_limit:
                self.pending.append(item)
            else:
                self.overflow.append(item)
            self.cv.notify()
        if self.progress:
            self.progress.push(1, spider=depth > 0)
        return True

    def _refill_locked(self) -> None:
        while self.overflow and len(self.pending) < self.queue_limit:
            self.pending.append(self.overflow.popleft())

    # ---- processing --------------------------------------------------
    def _process(self, url: str, domain: str, depth: int) -> tuple[dict | None, bool]:
        from .extract import build_record

        fetcher = self._fetchers.setdefault(threading.get_ident(),
                                            self.fetcher_factory(self.timeout))
        result = fetcher.get(url)
        if not result.ok:
            if self.log:
                self.log.error(url, "fetch", result.error or "unknown error",
                               {"status": result.status,
                                "elapsed": round(result.elapsed, 3)})
                self.log.page(url=url, status=result.status, ok=False,
                              error=result.error, depth=depth,
                              elapsed=round(result.elapsed, 3))
            return None, False
        try:
            record = build_record(result.url, result.status, result.body,
                                  result.content_type)
        except Exception as exc:  # noqa: BLE001 - parse errors are logged
            if self.log:
                self.log.error(url, "parse", exc)
                self.log.page(url=url, status=result.status, ok=False,
                              error=f"parse: {exc}", depth=depth,
                              elapsed=round(result.elapsed, 3))
            return None, False
        record["elapsed"] = round(result.elapsed, 3)
        record["depth"] = depth
        record["fetched_as"] = result.url
        record["headers"] = Fetcher.meta(result)
        if self.log:
            self.log.page(url=url, status=result.status, ok=True, depth=depth,
                          title=record.get("title"),
                          links=len(record.get("links") or []),
                          tables=len(record.get("tables") or []),
                          images=len(record.get("images") or []),
                          text_chars=len(record.get("text") or ""),
                          elapsed=round(result.elapsed, 3))
        # Depth 1 only: expand links found on a seed page, never deeper.
        if self.spider and depth == 0:
            for link in record.get("links") or []:
                href = link.get("href")
                if not href or not is_crawlable(href):
                    continue
                if same_site(href, domain):
                    self.add(href, domain, depth + 1)
        return record, True

    def _worker(self) -> None:
        while True:
            with self.cv:
                while not self.pending and self.active > 0:
                    self.cv.wait()
                if not self.pending:
                    self.cv.notify_all()
                    break
                url, domain, depth = self.pending.popleft()
                self._refill_locked()
                self.active += 1
            ok = False
            try:
                record, ok = self._process(url, domain, depth)
                if record is not None:
                    with self.cv:
                        self.records.append(record)
            except Exception as exc:  # noqa: BLE001 - worker must survive
                if self.log:
                    self.log.error(url, "worker", exc)
            finally:
                with self.cv:
                    self.active -= 1
                self.progress.finish_task(ok)
                with self.cv:
                    self.cv.notify_all()

    # ---- run ---------------------------------------------------------
    def run(self, urls: Iterable[str]) -> list[dict[str, Any]]:
        added = 0
        for raw in urls:
            if self.add(raw, depth=0):
                added += 1
        if self.log:
            self.log.totals(queued=added)
        self.progress.seed(added)
        workers = min(self.workers, max(1, added))
        threads = [threading.Thread(target=self._worker, daemon=True,
                                    name=f"crawl-{i}")
                   for i in range(workers)]
        started = 0
        try:
            for t in threads:
                t.start()
                started += 1
            for t in threads:
                t.join()
        except RuntimeError as exc:  # no thread support on this host
            if self.log:
                self.log.error(None, "threads", exc,
                               {"fallback": "sequential"})
            for t in threads[:started]:
                t.join(timeout=0.1)
            self._drain_sequentially()
        for f in self._fetchers.values():
            f.close()
        return self.records

    def _drain_sequentially(self) -> None:
        """Same queue semantics, one URL at a time (no threads available)."""
        while True:
            with self.cv:
                if not self.pending:
                    break
                url, domain, depth = self.pending.popleft()
                self._refill_locked()
                self.active += 1
            ok = False
            try:
                record, ok = self._process(url, domain, depth)
                if record is not None:
                    self.records.append(record)
            except Exception as exc:  # noqa: BLE001
                if self.log:
                    self.log.error(url, "worker", exc)
            finally:
                with self.cv:
                    self.active -= 1
                self.progress.finish_task(ok)
