#!/usr/bin/env python3
"""Cut a release: bump versions, commit, tag.

Usage
-----
    python scripts/release.py patch            # 1.0.0 -> 1.0.1
    python scripts/release.py minor            # 1.0.0 -> 1.1.0
    python scripts/release.py major            # 1.0.0 -> 2.0.0
    python scripts/release.py 1.4.2            # explicit version
    python scripts/release.py patch --dry-run  # show what would change
    python scripts/release.py patch --push     # also push commit + tag

Bumps `version` in pyproject.toml and `__version__` in bs4scraper/__init__.py,
verifies they match, runs the offline self-test, then commits and tags
`v<version>`. No Makefile, no dependencies beyond the stdlib.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "pyproject.toml"
INIT = ROOT / "bs4scraper" / "__init__.py"

SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
PYPROJECT_VERSION = re.compile(r'(?m)^version\s*=\s*"([^"]+)"')
INIT_VERSION = re.compile(r'(?m)^__version__\s*=\s*"([^"]+)"')


def git(*args: str, check: bool = True, capture: bool = False) -> str:
    try:
        result = subprocess.run(
            ["git", *args], cwd=ROOT, text=True,
            check=False, capture_output=capture or check is False,
        )
    except (FileNotFoundError, OSError) as exc:
        raise SystemExit(
            f"could not run git ({exc}). Release needs a normal shell with git "
            "installed - use --dry-run to preview the version bump without it.")
    if check and result.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed:\n"
                         f"{(result.stderr or result.stdout).strip()}")
    return (result.stdout or "").strip() if capture else ""


def current_version() -> str:
    py = PYPROJECT_VERSION.search(PYPROJECT.read_text(encoding="utf-8"))
    init = INIT_VERSION.search(INIT.read_text(encoding="utf-8"))
    if not py:
        raise SystemExit("no `version` found in pyproject.toml")
    if not init:
        raise SystemExit("no `__version__` found in bs4scraper/__init__.py")
    if py.group(1) != init.group(1):
        raise SystemExit(
            f"versions already disagree: pyproject {py.group(1)} "
            f"vs __init__ {init.group(1)} - fix before releasing")
    return py.group(1)


def next_version(current: str, bump: str) -> str:
    if SEMVER.match(bump):
        return bump
    match = SEMVER.match(current)
    if not match:
        raise SystemExit(f"current version {current!r} is not semver X.Y.Z")
    major, minor, patch = (int(p) for p in match.groups())
    if bump == "major":
        return f"{major + 1}.0.0"
    if bump == "minor":
        return f"{major}.{minor + 1}.0"
    if bump == "patch":
        return f"{major}.{minor}.{patch + 1}"
    raise SystemExit(f"unknown bump {bump!r} (use patch, minor, major or X.Y.Z)")


def write_versions(version: str, dry_run: bool) -> list[str]:
    changed = []
    for path, pattern in ((PYPROJECT, PYPROJECT_VERSION), (INIT, INIT_VERSION)):
        text = path.read_text(encoding="utf-8")
        new, count = pattern.subn(
            lambda m: m.group(0).replace(m.group(1), version), text, count=1)
        if count != 1:
            raise SystemExit(f"could not rewrite version in {path.name}")
        if new != text:
            changed.append(str(path.relative_to(ROOT)))
            if not dry_run:
                path.write_text(new, encoding="utf-8")
    return changed


def run_selftest() -> None:
    try:
        result = subprocess.run(
            [sys.executable, "-m", "selftest"], cwd=ROOT, text=True,
            capture_output=True,
        )
    except (FileNotFoundError, OSError) as exc:
        raise SystemExit(f"could not run the self-test ({exc}); "
                         "re-run with --no-test to skip it")
    tail = "\n".join((result.stdout or "").strip().splitlines()[-3:])
    if result.returncode != 0:
        print(tail, file=sys.stderr)
        raise SystemExit("self-test failed - not tagging")
    print(f"self-test ok  ({tail.splitlines()[-1] if tail else 'passed'})")


def ensure_clean(tag: str) -> None:
    if git("status", "--porcelain", capture=True):
        raise SystemExit(
            "working tree is dirty - commit or stash first so the tag points "
            "at a known state")
    if git("tag", "--list", tag, capture=True):
        raise SystemExit(f"tag {tag} already exists")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("bump", help="patch | minor | major | X.Y.Z")
    parser.add_argument("--dry-run", action="store_true",
                        help="show the changes without writing or tagging")
    parser.add_argument("--push", action="store_true",
                        help="push the version commit and tag to origin")
    parser.add_argument("--no-test", action="store_true",
                        help="skip the offline self-test")
    parser.add_argument("-m", "--message", default=None,
                        help="extra text for the commit body")
    args = parser.parse_args(argv)

    old = current_version()
    new = next_version(old, args.bump)
    tag = f"v{new}"

    if not SEMVER.match(new):
        raise SystemExit(f"resulting version {new!r} is not semver")
    if new == old:
        raise SystemExit(f"version is already {old}")

    print(f"{old} -> {new}  (tag {tag})")
    if args.dry_run:
        changed = write_versions(new, dry_run=True)
        print("would change: " + (", ".join(changed) or "nothing"))
        return 0

    ensure_clean(tag)
    changed = write_versions(new, dry_run=False)
    if not changed:
        raise SystemExit("no files changed - is the version already bumped?")

    if not args.no_test:
        run_selftest()

    body = ["Release", "", f"- version {new}"]
    if args.message:
        body += ["", args.message.strip()]
    git("add", *changed)
    git("commit", "-m", "\n".join(body))
    git("tag", "-a", tag, "-m", f"bs4-url-scraper {new}")
    print(f"committed and tagged {tag}")

    if args.push:
        git("push", "origin", "HEAD")
        git("push", "origin", tag)
        print(f"pushed commit and {tag} to origin")
    else:
        print("not pushed - run: git push --follow-tags")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
