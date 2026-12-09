"""URL normalisation and same-domain (depth 1) spidering rules."""

from __future__ import annotations

import re
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit

# Common multi-label public suffixes, so example.co.uk and example.com are
# both treated as one "site". Not a full PSL, just the usual suspects.
MULTI_SUFFIX = {
    "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk", "net.uk", "sch.uk",
    "co.jp", "or.jp", "ne.jp", "ac.jp", "go.jp",
    "com.au", "net.au", "org.au", "edu.au", "gov.au", "id.au",
    "co.nz", "net.nz", "org.nz", "govt.nz",
    "co.za", "org.za", "net.za", "gov.za",
    "com.br", "net.br", "org.br", "gov.br",
    "com.mx", "com.ar", "com.co", "com.pe", "com.ve", "com.ec", "com.uy",
    "com.py", "com.bo", "com.gt", "com.do", "com.cu", "com.ni", "com.pa",
    "co.in", "net.in", "org.in", "gov.in", "co.kr", "or.kr", "go.kr",
    "com.cn", "net.cn", "org.cn", "gov.cn", "com.tw", "com.hk", "com.sg",
    "com.tr", "com.ua", "co.il", "com.es", "com.pl", "co.id", "com.my",
    "com.ph", "com.vn", "co.th", "com.pk", "com.eg", "com.ng", "com.sa",
    "co.ae", "co.ke", "co.tz", "com.gh", "com.gr", "com.pt", "com.ro",
    "com.ru", "com.sk", "com.hr", "com.lt", "com.lv", "com.ee",
}

SKIP_SCHEMES = {"mailto", "javascript", "data", "tel", "sms", "magnet", "ftp"}
SKIP_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico", ".bmp",
    ".mp3", ".mp4", ".avi", ".mkv", ".webm", ".mov", ".wav", ".flac",
    ".zip", ".rar", ".7z", ".gz", ".tar", ".bz2", ".xz",
    ".exe", ".dmg", ".msi", ".apk", ".iso", ".deb", ".rpm",
    ".css", ".js", ".woff", ".woff2", ".ttf", ".eot", ".map",
)
SITE_REGEX = re.compile(r"^[a-z0-9.-]+$")


def registrable_domain(host: str) -> str:
    """example.co.uk -> example.co.uk ; sub.example.com -> example.com."""
    host = (host or "").lower().rstrip(".")
    if not host:
        return ""
    if re.fullmatch(r"[\d.]+", host) or ":" in host:  # IPv4 / IPv6 literal
        return host
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    if len(parts) >= 3 and ".".join(parts[-2:]) in MULTI_SUFFIX:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def normalize(url: str, base: str | None = None) -> str | None:
    """Resolve against base, drop fragments, keep http(s) only."""
    url = (url or "").strip()
    if not url or url.startswith("#"):
        return None
    if base:
        url = urljoin(base, url)
    url, _ = urldefrag(url)
    if "://" not in url:
        if url.startswith("//"):
            url = "https:" + url
        elif re.match(r"^[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", url):
            url = "https://" + url
        else:
            return None
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https"):
        return None
    host = parts.netloc.lower()
    if not host or not SITE_REGEX.match(host.split(":")[0]):
        return None
    return urlunsplit(
        (parts.scheme.lower(), host, parts.path or "/", parts.query, "")
    )


def seed_key(url: str) -> str:
    """Canonical identity of a URL for de-duplication."""
    parts = urlsplit(url)
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, ""))


def is_crawlable(url: str) -> bool:
    return not urlsplit(url).path.lower().endswith(SKIP_EXTENSIONS)


def same_site(url: str, seed_domain: str) -> bool:
    """Depth-1 rule: a link must sit on the seed's registrable domain."""
    host = urlsplit(url).netloc.split(":")[0]
    return registrable_domain(host) == seed_domain
