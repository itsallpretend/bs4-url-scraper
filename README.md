# bs4 URL Scraper

BeautifulSoup-based scraper that turns HTML/XML pages into structured JSON.
Give it one URL, a text file of URLs, or pipe them in on stdin. Optional
depth-1 spidering follows only same-site links.

## Install

With [uv](https://docs.astral.sh/uv/) (recommended — it also manages the
virtualenv and the lockfile):

```bash
uv sync                     # creates .venv and installs everything
uv run bs4scraper -u https://example.com
```

Or install it into any environment, after which `bs4scraper` is on your PATH:

```bash
uv pip install -e .         # or: pip install -e .
bs4scraper -f urls.txt -x -s
```

No install at all? `python -m bs4scraper ...` works from a checkout with
`pip install -r requirements.txt`.

## Usage

```bash
uv run bs4scraper -u https://example.com               # single URL (default)
uv run bs4scraper -f urls.txt                          # one URL per line
cat urls.txt | uv run bs4scraper -x                    # stdin + spidering
uv run bs4scraper -f urls.txt -x -o Out/data.json -s
```

## Flags

| flag | meaning |
|---|---|
| `-u URL` | process a single URL |
| `-f FILE` | text file of URLs (blank lines and `#` comments skipped) |
| *(stdin)* | piped URLs, used when neither `-u` nor `-f` is given |
| `-x` | spider: also process links found on each page, **depth 1 only**, same registrable domain as the seed URL |
| `-s` | silent: no live output; the final summary line still prints |
| `-o PATH` | JSON output file (default `Out/{date}_ {time}_data.json`) |
| `--workers N` | parallel workers, **hard limit 4** (default 4) |
| `--queue N` | queue ceiling, **max 5** at a time (default 5) |
| `-t SECONDS` | per-request timeout (default 20) |
| `--log-dir DIR` | log folder (default `Logs`) |
| `--pretty` | indent the output JSON |

Passing several bare URLs at once (`python -m bs4scraper URL1 URL2`) works and
is independent — each seed gets its own domain for the depth-1 rule.

## Output

`Out/*_data.json`:

```json
{"generated": "...", "session": {...},
 "records": [{"url": "...", "status": 200, "title": "...", "description": "...",
              "canonical": "...", "lang": "en",
              "structure": [{"type": "heading", "text": "..."}],
              "tables": [{"header": ["k"], "rows": [["v"]]}],
              "links": [{"href": "...", "text": "..."}],
              "images": [{"src": "...", "alt": "..."}],
              "feed_items": [], "text": "...", "meta": {}, "assets": [],
              "elapsed": 0.31, "depth": 0, "fetched_as": "...", "headers": {}}]}
```

RSS/Atom/RDF feeds fill `feed_items` instead of `text`. Every run also writes
`Logs/{date}_ {time}_log.json` with the args used, per-page metadata and every
error (fetch, HTTP status, parse), flushed after each event so a crash keeps
what happened.

## Live progress

Without `-s`, one line is redrawn on stderr:

```
[######------] 42.9%  done 3/7  queue 3  left ~0:12  0.41/s  active 1
```

The total is `done + queue + active`, so it **grows** when spidering adds URLs
and the percentage **drops** accordingly, then climbs as those are processed.
Elapsed, rate, ETA and the spider-added count update with it. Narrow terminals
drop the least important fields first.

At the end:

```
7 URLs processed within 0, + 12, + 431.
```

`{minutes}, + {seconds}, + {milliseconds}`.

## Behaviour notes

- Only `http`/`https` are fetched; `mailto:`, `javascript:`, `#fragments`,
  images/archives/assets (`.jpg`, `.zip`, `.js`, …) are ignored.
- URLs are de-duplicated by scheme+host+path+query (trailing slash and
  fragments normalised), so spidering will not revisit a page.
- A page only contributes new URLs while at depth 0, which caps the crawl at
  one hop from each seed.
- Bodies over 12 MB and non-markup content types are skipped and logged.
- If the host cannot start threads (some restricted sandboxes), the crawler
  falls back to sequential processing with the same queue rules and records
  `"fallback": "sequential"` in the log.

## Tests

```bash
python -m selftest      # 30 offline checks, no network
```

Covers normalisation, TLD matching, extraction (HTML, tables, RSS), depth-1
spidering, the offsite/asset filters, the 4/5 caps, progress counters, log
file naming and error capture.

CI runs the suite on Python 3.10, 3.12 and 3.13 — once with plain pip and
`python -m selftest`, once through `uv sync` + `uv run bs4scraper` — plus a CLI
smoke test (`.github/workflows/tests.yml`).

## Releasing

No Makefile — one script, stdlib only:

```bash
uv run python scripts/release.py patch      # 1.0.0 -> 1.0.1
uv run python scripts/release.py minor     # 1.0.0 -> 1.1.0
uv run python scripts/release.py 2.0.0     # explicit
uv run python scripts/release.py patch --dry-run   # preview only
uv run python scripts/release.py patch --push      # also push commit + tag
```

It refuses to run on a dirty tree or a duplicate tag, rewrites `version` in
`pyproject.toml` and `__version__` in `bs4scraper/__init__.py`, checks the two
agree, runs the offline self-test, then commits and creates annotated tag
`vX.Y.Z`. Pushing the tag triggers `.github/workflows/release.yml`, which
re-checks that the tag matches the declared version, reruns the tests, builds
sdist + wheel with `uv build` and publishes a GitHub release with both
artifacts attached.

## Reproducible installs (uv.lock)

The project declares dependencies loosely in `pyproject.toml`. For a
byte-identical environment, commit a lockfile:

```bash
uv lock            # writes uv.lock (first time: needs network)
uv sync --frozen   # installs exactly what uv.lock pins
git add uv.lock && git commit -m "Add uv.lock"
```

With `uv.lock` present, `uv sync --frozen` fails instead of silently resolving
newer versions, and the CI uv job switches from "lock is absent" to
`uv lock --check`, so a stale lock turns the build red. Regenerate after any
dependency change with `uv lock --upgrade-package <name>` (single package) or
`uv lock --upgrade` (everything).

## Type information

`bs4scraper/py.typed` marks the package as typed, so mypy/pyright users get the
annotations instead of "module is untyped" warnings.

## License

MIT — see [LICENSE](LICENSE).
