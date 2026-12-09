"""Command line entry point: python -m bs4scraper [options] [URL ...]"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from . import __version__
from .crawler import MAX_QUEUE, MAX_WORKERS, Crawler
from .logging_util import SessionLog
from .progress import Progress, Ticker
from .spider import normalize


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="bs4scraper",
        description="Scrape HTML/XML with BeautifulSoup into structured JSON. "
                    "Give URLs with -u, a file of URLs with -f, or pipe them on stdin.",
        epilog="Examples:\n"
               "  bs4scraper -u https://example.com\n"
               "  bs4scraper -f urls.txt -x -o data.json\n"
               "  cat urls.txt | bs4scraper -x -s\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    src = p.add_mutually_exclusive_group()
    src.add_argument("-u", "--url", help="single URL to process")
    src.add_argument("-f", "--file", help="text file with one URL per line")
    p.add_argument("urls", nargs="*", metavar="URL",
                   help="URLs as bare arguments (single URL is the default)")
    p.add_argument("-x", "--spider", action="store_true",
                   help="also queue same-domain links from each page (depth 1)")
    p.add_argument("-s", "--silent", action="store_true",
                   help="no live output; print only the final summary")
    p.add_argument("-o", "--output", default=None,
                   help="JSON output path (default: Out/<date>_<time>_data.json)")
    p.add_argument("--workers", type=int, default=MAX_WORKERS,
                   help=f"parallel workers, hard limit {MAX_WORKERS} (default 4)")
    p.add_argument("--queue", type=int, default=MAX_QUEUE, dest="queue_limit",
                   help=f"queue ceiling, max {MAX_QUEUE} (default 5)")
    p.add_argument("-t", "--timeout", type=float, default=20.0,
                   help="per-request timeout in seconds (default 20)")
    p.add_argument("--log-dir", default="Logs",
                   help="folder for the session log (default Logs)")
    p.add_argument("--pretty", action="store_true",
                   help="indent the JSON output file")
    p.add_argument("-V", "--version", action="version",
                   version=f"bs4scraper {__version__}")
    return p


def read_urls(args: argparse.Namespace) -> list[str]:
    raw: list[str] = []
    if args.file:
        path = Path(args.file)
        if not path.is_file():
            fail(f"file not found: {path}")
        raw = path.read_text(encoding="utf-8", errors="replace").splitlines()
    elif args.url:
        raw = [args.url]
    elif args.urls:
        raw = list(args.urls)
    elif not sys.stdin.isatty():
        raw = sys.stdin.read().splitlines()
    if not raw:
        fail("no URLs given - pass -u URL, -f FILE, pipe them in, or type one below.")
    cleaned: list[str] = []
    for line in raw:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        url = normalize(line)
        if url:
            cleaned.append(url)
    if not cleaned:
        fail("no valid http(s) URLs found in the input.")
    return cleaned


def fail(message: str) -> None:
    """Graceful exit; asks for a URL when a human is at the keyboard."""
    print(f"error: {message}", file=sys.stderr)
    if sys.stdin.isatty():
        try:
            typed = input("Enter a URL to process (blank to quit): ").strip()
        except (EOFError, KeyboardInterrupt):
            typed = ""
        url = normalize(typed) if typed else None
        if url:
            print(f"using {url}", file=sys.stderr)
            raise SystemExit(run([url], None, []) or 0)
    raise SystemExit(2)


def format_duration(seconds: float) -> str:
    total_ms = int(round(seconds * 1000))
    minutes, rest = divmod(total_ms, 60_000)
    secs, millis = divmod(rest, 1000)
    return f"{minutes}, + {secs}, + {millis}"


def default_output() -> Path:
    stamp = datetime.now()
    return Path("Out") / f"{stamp:%Y-%m-%d}_ {stamp:%H-%M-%S}_data.json"


def run(urls: list[str], output: str | None, log: list[SessionLog] | None,
        spider: bool = False, silent: bool = False, workers: int = MAX_WORKERS,
        queue_limit: int = MAX_QUEUE, timeout: float = 20.0,
        log_dir: str = "Logs", pretty: bool = False) -> int:
    started = time.monotonic()
    session = SessionLog(log_dir)
    session.set_args({"count": len(urls), "spider": spider, "silent": silent,
                      "workers": workers, "queue": queue_limit,
                      "timeout": timeout, "output": output})
    progress = Progress(silent=silent)
    crawler = Crawler(spider=spider, workers=workers, queue_limit=queue_limit,
                      timeout=timeout, log=session, progress=progress)

    with Ticker(progress):
        records = crawler.run(urls)
    progress.clear()

    out_path = Path(output) if output else default_output()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "session": {
            "log": str(session.path),
            "spider": spider,
            "workers": crawler.workers,
            "queue_limit": crawler.queue_limit,
            "requested": len(urls),
            "records": len(records),
        },
        "records": records,
    }
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False,
                   indent=2 if pretty else None),
        encoding="utf-8")

    snap = progress.snapshot()
    session.totals(queued=snap["queued"], done=snap["done"], ok=snap["ok"],
                   failed=snap["failed"], added_by_spider=snap["spider_added"])
    session.close()

    elapsed = time.monotonic() - started
    print(f"{len(records)} URLs processed within {format_duration(elapsed)}.")
    if not silent:
        print(f"  ok {snap['ok']}  failed {snap['failed']}  "
              f"added by spider {snap['spider_added']}  "
              f"queue left {snap['queued']}")
        print(f"  data  {out_path}")
        print(f"  log   {session.path}")
    if log is not None:
        log.append(session)
    return 0 if records else 1


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    urls = read_urls(args)
    return run(urls, args.output, None, spider=args.spider, silent=args.silent,
               workers=args.workers, queue_limit=args.queue_limit,
               timeout=args.timeout, log_dir=args.log_dir, pretty=args.pretty)


if __name__ == "__main__":
    sys.exit(main())
