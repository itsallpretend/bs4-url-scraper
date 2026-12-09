"""Offline self-test: no network needed.

Run:  python -m selftest      (or: python selftest.py)
It feeds a fake fetcher into the crawler and checks extraction, spidering
rules (depth 1, same site only), the queue ceilings, logging and summary.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from bs4scraper.crawler import MAX_QUEUE, MAX_WORKERS, Crawler
from bs4scraper.extract import build_record
from bs4scraper.fetcher import FetchResult
from bs4scraper.logging_util import SessionLog
from bs4scraper.progress import Progress
from bs4scraper.spider import normalize, registrable_domain, same_site

PAGES = {
    "https://example.com/": """
        <!doctype html><html lang="en"><head>
          <title>Example Site</title>
          <meta name="description" content="A demo page">
          <link rel="canonical" href="https://example.com/">
        </head><body>
          <h1>Welcome</h1>
          <p>Hello <a href="/about/">about</a> page.</p>
          <ul><li>one</li><li>two</li></ul>
          <table><tr><th>k</th><th>v</th></tr>
                 <tr><td>a</td><td>1</td></tr></table>
          <a href="https://example.com/about/">About</a>
          <a href="https://example.com/deep/next/">Next</a>
          <a href="https://other.org/x">Offsite</a>
          <a href="/file.pdf">PDF</a>
          <img src="/logo.png" alt="logo">
        </body></html>""",
    "https://example.com/about/": """
        <html><head><title>About</title></head><body>
          <h2>About us</h2><p>Text.</p>
          <a href="/contact/">Contact</a>
          <a href="https://example.com/deep/next/">Next</a>
        </body></html>""",
    "https://example.com/deep/next/": "<html><body><p>depth 1</p></body></html>",
    "https://other.org/x": "<html><body><p>other</p></body></html>",
    "https://example.com/contact/": "<html><body><p>contact</p></body></html>",
    "https://example.com/feed.xml": """<?xml version="1.0"?>
        <rss version="2.0"><channel><title>Feed</title>
        <item><title>One</title><link>https://example.com/1</link></item>
        <item><title>Two</title><link>https://example.com/2</link></item>
        </channel></rss>""",
}

FAILURES: list[str] = []


def flatten(nodes: list[dict]) -> list[dict]:
    out: list[dict] = []
    for node in nodes or []:
        out.append(node)
        out.extend(flatten(node.get("children") or []))
    return out


def check(name: str, condition: bool, detail: str = "") -> None:
    print(("PASS " if condition else "FAIL ") + name +
          (f"  ({detail})" if detail and not condition else ""))
    if not condition:
        FAILURES.append(name)


class FakeFetcher:
    def __init__(self, timeout: float = 20.0):
        self.timeout = timeout

    def get(self, url: str) -> FetchResult:
        body = PAGES.get(url)
        if body is None:
            return FetchResult(url=url, status=404, error="HTTP 404")
        ctype = ("application/rss+xml" if url.endswith(".xml")
                 else "text/html; charset=utf-8")
        return FetchResult(url=url, status=200, content_type=ctype,
                           body=body.encode(), elapsed=0.01,
                           headers={"Content-Type": ctype})

    def close(self) -> None:
        pass


def test_normalize() -> None:
    check("normalize adds scheme", normalize("example.com") == "https://example.com/")
    check("normalize drops fragment",
          normalize("https://a.com/x#frag") == "https://a.com/x")
    check("normalize rejects mailto", normalize("mailto:a@b.c") is None)
    check("registrable domain strips www",
          registrable_domain("www.news.bbc.co.uk") == "bbc.co.uk")
    check("same_site matches subdomain",
          same_site("https://www.example.com/a", "example.com"))
    check("same_site rejects other TLD",
          not same_site("https://example.org/a", "example.com"))


def test_extract() -> None:
    rec = build_record("https://example.com/", 200,
                       PAGES["https://example.com/"].encode(), "text/html")
    check("title extracted", rec["title"] == "Example Site")
    check("description extracted", rec["description"] == "A demo page")
    check("canonical extracted", rec["canonical"] == "https://example.com/")
    check("h1 in structure",
          any(n.get("text") == "Welcome" and n.get("type") == "heading"
              for n in rec["structure"]))
    check("list items kept",
          any(n.get("type") == "item" for n in flatten(rec["structure"])),
          str(flatten(rec["structure"]))[:120])
    check("table parsed", rec["tables"] and rec["tables"][0]["header"] == ["k", "v"],
          str(rec["tables"])[:80])
    hrefs = {l["href"] for l in rec["links"]}
    check("links absolute", "https://example.com/about/" in hrefs)
    check("images found", rec["images"] and rec["images"][0]["src"].endswith("logo.png"))
    check("text body non-empty", "Hello" in (rec["text"] or ""))
    check("script/style excluded from text",
          "function" not in (rec["text"] or ""))

    feed = build_record("https://example.com/feed.xml", 200,
                        PAGES["https://example.com/feed.xml"].encode(),
                        "application/rss+xml")
    check("rss items parsed", len(feed["feed_items"]) == 2,
          str(feed["feed_items"])[:80])
    check("rss titles", feed["feed_items"][0]["title"] == "One")


def test_crawl(tmp: Path) -> None:
    log = SessionLog(tmp / "Logs")
    progress = Progress(silent=True)
    crawler = Crawler(spider=True, log=log, progress=progress,
                      fetcher_factory=FakeFetcher)
    records = crawler.run(["https://example.com/"])
    urls = sorted(r["url"] for r in records)

    check("depth 1 spread", "https://example.com/about/" in urls, str(urls))
    check("depth 1 seed link included", "https://example.com/deep/next/" in urls)
    check("no depth 2 expansion",
          "https://example.com/contact/" not in urls, str(urls))
    check("offsite ignored", all("other.org" not in u for u in urls), str(urls))
    check("non-http asset ignored", all(not u.endswith(".pdf") for u in urls), str(urls))
    check("workers capped", crawler.workers <= MAX_WORKERS == 4)
    check("queue capped", crawler.queue_limit <= MAX_QUEUE == 5)
    snap = progress.snapshot()
    check("progress counted", snap["done"] == 4 and snap["queued"] == 0
          and snap["ok"] == len(records) and snap["failed"] == 1,
          str(snap))
    check("error logged", log.path.exists())
    log.close()
    data = json.loads(log.path.read_text())
    check("log has errors", any("404" in (e.get("error") or "").lower()
                                or e.get("status") == 404
                                for e in data["pages"] + data["errors"]))
    log_path = log.path
    check("log naming convention", log_path.name.endswith("_log.json")
          and "_ " in log_path.name, log_path.name)


def test_no_spider(tmp: Path) -> None:
    progress = Progress(silent=True)
    crawler = Crawler(spider=False, progress=progress, fetcher_factory=FakeFetcher)
    records = crawler.run(["https://example.com/", "https://other.org/x"])
    check("no spider keeps seeds only", len(records) == 2, str(len(records)))
    check("independent URLs both processed",
          {r["url"] for r in records} == {"https://example.com/", "https://other.org/x"})


def main() -> int:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        test_normalize()
        test_extract()
        test_crawl(tmp)
        test_no_spider(tmp)
    print()
    if FAILURES:
        print(f"{len(FAILURES)} check(s) failed: {', '.join(FAILURES)}")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
