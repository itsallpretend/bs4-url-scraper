"""HTTP fetching with a polite, bounded client."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import requests
from requests.adapters import HTTPAdapter

try:  # urllib3 v1 and v2 naming
    from urllib3.util.retry import Retry
except Exception:  # pragma: no cover
    Retry = None  # type: ignore

USER_AGENT = ("Mozilla/5.0 (compatible; bs4scraper/1.0; "
              "+https://example.invalid/bot) Python-requests")
MAX_BYTES = 12 * 1024 * 1024          # refuse to slurp huge files
HTML_TYPES = ("text/html", "application/xhtml", "text/xml",
              "application/xml", "application/rss", "application/atom",
              "application/json", "text/plain")


@dataclass
class FetchResult:
    url: str
    status: int = 0
    content_type: str = ""
    body: bytes = b""
    elapsed: float = 0.0
    headers: dict[str, str] = field(default_factory=dict)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and 200 <= self.status < 300


class Fetcher:
    """One instance per worker thread; requests.Session is not thread-safe."""

    def __init__(self, timeout: float = 20.0, retries: int = 2):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        })
        if Retry is not None:
            retry = Retry(total=retries, backoff_factor=0.6,
                          status_forcelist=(429, 500, 502, 503, 504),
                          allowed_methods=frozenset({"GET", "HEAD"}),
                          raise_on_status=False)
            adapter = HTTPAdapter(max_retries=retry, pool_maxsize=8)
            self.session.mount("http://", adapter)
            self.session.mount("https://", adapter)

    def get(self, url: str) -> FetchResult:
        result = FetchResult(url=url)
        started = time.monotonic()
        try:
            with self.session.get(url, timeout=self.timeout,
                                  stream=True, allow_redirects=True) as resp:
                result.status = resp.status_code
                result.content_type = (resp.headers.get("Content-Type") or "").lower()
                result.headers = dict(resp.headers)
                result.url = resp.url
                if not 200 <= resp.status_code < 300:
                    result.error = f"HTTP {resp.status_code}"
                    return result
                if not any(t in result.content_type for t in HTML_TYPES):
                    result.error = f"unsupported content-type: {result.content_type or 'unknown'}"
                    return result
                chunks, size = [], 0
                for chunk in resp.iter_content(64 * 1024):
                    if not chunk:
                        continue
                    size += len(chunk)
                    if size > MAX_BYTES:
                        result.error = f"body exceeds {MAX_BYTES} bytes"
                        return result
                    chunks.append(chunk)
                result.body = b"".join(chunks)
        except requests.RequestException as exc:
            result.error = f"{type(exc).__name__}: {exc}"
        except Exception as exc:  # noqa: BLE001 - logged, never fatal
            result.error = f"{type(exc).__name__}: {exc}"
        finally:
            result.elapsed = time.monotonic() - started
        return result

    def close(self) -> None:
        try:
            self.session.close()
        except Exception:
            pass

    @staticmethod
    def meta(result: FetchResult) -> dict[str, Any]:
        keep = ("content-type", "content-length", "server", "last-modified",
                "etag", "content-language", "cache-control")
        return {k: v for k, v in result.headers.items() if k.lower() in keep}
