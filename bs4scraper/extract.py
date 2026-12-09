"""Turn one HTML/XML document into structured JSON with BeautifulSoup."""

from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup, Comment, Tag

from .spider import normalize

PARSERS = ("lxml", "html.parser")
META_SKIP = {"viewport", "theme-color", "apple-mobile-web-app-capable",
             "format-detection", "msapplication-tilecolor"}
TRIM = re.compile(r"\s+")

# HTML5 tag -> family, used when serialising the element tree.
INLINE = {
    "a", "b", "i", "u", "s", "em", "strong", "span", "small", "code", "sub",
    "sup", "mark", "abbr", "cite", "q", "var", "kbd", "samp", "time", "br",
}
BLOCK = {
    "h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol", "li", "table",
    "thead", "tbody", "tfoot", "tr", "th", "td", "pre", "blockquote", "hr",
    "dl", "dt", "dd", "section", "article", "div", "form",
}
BLOCK_ALIAS = {
    "h1": "heading", "h2": "heading", "h3": "heading", "h4": "heading",
    "h5": "heading", "h6": "heading", "ul": "list", "ol": "list",
    "li": "item", "tr": "row", "th": "cell", "td": "cell", "pre": "code",
    "blockquote": "quote", "hr": "separator", "dl": "list", "dt": "term",
    "dd": "definition", "thead": "group", "tbody": "group",
    "tfoot": "group", "article": "section", "section": "section",
}
# Tags whose text is never content.
DROP_TAGS = {"script", "style", "noscript", "template", "svg", "iframe",
             "link", "meta", "head", "title"}


def _clean(text: str) -> str:
    return TRIM.sub(" ", text or "").strip()


def make_soup(markup: bytes | str, xml: bool = False) -> BeautifulSoup:
    if xml:
        return BeautifulSoup(markup, "xml" if _has_lxml() else "html.parser",
                            from_encoding="utf-8")
    for parser in PARSERS:
        try:
            return BeautifulSoup(markup, parser, from_encoding="utf-8")
        except Exception:
            continue
    return BeautifulSoup(markup, "html.parser", from_encoding="utf-8")


def _has_lxml() -> bool:
    try:
        import lxml  # noqa: F401
        return True
    except Exception:
        return False


def is_xml(soup: BeautifulSoup) -> bool:
    return soup.find() is not None and soup.find().name != "html" and \
        soup.find("html") is None


def head_data(soup: BeautifulSoup) -> dict[str, Any]:
    out: dict[str, Any] = {"title": None, "description": None,
                           "canonical": None, "lang": None, "meta": {},
                           "links": []}
    if soup.title and soup.title.string:
        out["title"] = _clean(soup.title.string)
    html_tag = soup.find("html")
    if isinstance(html_tag, Tag):
        out["lang"] = html_tag.get("lang")
    for meta in soup.find_all("meta"):
        name = (meta.get("name") or meta.get("property") or
                meta.get("http-equiv") or "").lower()
        content = meta.get("content")
        if not name or content is None:
            continue
        if name == "description" and out["description"] is None:
            out["description"] = _clean(content)
        if name in META_SKIP:
            continue
        out["meta"].setdefault(name, _clean(content))
    for link in soup.find_all("link"):
        href = link.get("href")
        rel = " ".join(link.get("rel") or [])
        if not href:
            continue
        if "canonical" in rel and out["canonical"] is None:
            out["canonical"] = href
        out["links"].append({"rel": rel, "href": href,
                             "type": link.get("type")})
    return out


def _node(tag: Tag, allowed, base: str | None, depth: int) -> dict | None:
    """Serialise one element of `allowed` ({"h1", "p", "a", ...}) or None."""
    name = tag.name.lower() if tag.name else ""
    if name not in allowed or name in DROP_TAGS:
        return None
    if name == "a":
        href = normalize(tag.get("href") or "", base)
        text = _clean(tag.get_text(" ", strip=True))
        if not href and not text:
            return None
        node: dict[str, Any] = {"type": "link", "text": text,
                                "href": href or tag.get("href")}
        if depth == 0:
            return node
        kids = _children(tag, allowed, base, depth - 1, inline=True)
        if kids:
            node["children"] = kids
        return node
    if name == "img":
        src = normalize(tag.get("src") or tag.get("data-src") or "", base)
        if not src:
            return None
        return {"type": "image", "src": src,
                "alt": _clean(tag.get("alt") or "")}
    if name == "br" or name == "hr":
        return {"type": BLOCK_ALIAS.get(name, name), "text": ""}
    text = _clean(tag.get_text(" ", strip=True))
    if depth > 0:
        kids = _children(tag, allowed, base, depth - 1)
        if kids:
            node = {"type": BLOCK_ALIAS.get(name, name)}
            if text:
                node["text"] = text
            if name == "th" or name == "td":
                colspan, rowspan = tag.get("colspan"), tag.get("rowspan")
                if colspan:
                    node["colspan"] = colspan
                if rowspan:
                    node["rowspan"] = rowspan
            node["children"] = kids
            return node
    if not text:
        return None
    return {"type": BLOCK_ALIAS.get(name, name), "text": text}


def _children(tag: Tag, allowed, base: str | None, depth: int,
              inline: bool = False) -> list[dict]:
    out: list[dict] = []
    for child in tag.children:
        if isinstance(child, Comment):
            continue
        if not isinstance(child, Tag):
            continue
        node = _node(child, allowed, base, depth)
        if node:
            out.append(node)
    return out


def structure(soup: BeautifulSoup, base: str | None = None,
              depth: int = 2) -> list[dict]:
    """Nested blocks (headings, paragraphs, lists, tables) up to `depth`."""
    if is_xml(soup):
        root = soup.find()
        if root is None:
            return []
        return _xml_node(root, depth)
    body = soup.body or soup
    allowed = BLOCK | {"img"}
    return _children(body, allowed, base, max(depth, 0))


def _xml_node(tag: Tag, depth: int) -> list[dict]:
    node: dict[str, Any] = {"type": "element", "name": tag.name}
    if tag.attrs:
        node["attrs"] = {k: (v if isinstance(v, str) else " ".join(v))
                         for k, v in tag.attrs.items()}
    text = _clean(tag.get_text(" ", strip=True)) if not tag.find_all() else ""
    if text:
        node["text"] = text
    if depth > 0 and tag.find_all():
        kids = []
        for child in tag.find_all(recursive=False):
            kids.extend(_xml_node(child, depth - 1))
        if kids:
            node["children"] = kids
    return [node]


def text_of(soup: BeautifulSoup) -> str:
    for tag in soup.find_all(list(DROP_TAGS)):
        tag.decompose()
    body = soup.body or soup
    text = body.get_text(" ", strip=True)
    return _clean(text)


def tables(soup: BeautifulSoup) -> list[dict]:
    out = []
    for table in soup.find_all("table"):
        rows: list[list[str]] = []
        header: list[str] | None = None
        for tr in table.find_all("tr"):
            cells = tr.find_all(["th", "td"])
            values = [_clean(c.get_text(" ", strip=True)) for c in cells]
            if not values:
                continue
            if header is None and cells and cells[0].name == "th":
                header = values
                continue
            rows.append(values)
        if not rows and not header:
            continue
        entry: dict[str, Any] = {"rows": rows}
        if header:
            entry["header"] = header
        caption = table.find("caption")
        if caption:
            entry["caption"] = _clean(caption.get_text(" ", strip=True))
        out.append(entry)
    return out


def links(soup: BeautifulSoup, base: str | None = None) -> list[dict]:
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = normalize(a["href"], base)
        if not href or href in seen:
            continue
        seen.add(href)
        out.append({"href": href, "text": _clean(a.get_text(" ", strip=True)),
                    "rel": " ".join(a.get("rel") or []) or None})
    return out


def images(soup: BeautifulSoup, base: str | None = None) -> list[dict]:
    out, seen = [], set()
    for img in soup.find_all("img"):
        src = normalize(img.get("src") or img.get("data-src") or "", base)
        if not src or src in seen:
            continue
        seen.add(src)
        out.append({"src": src, "alt": _clean(img.get("alt") or "") or None})
    return out


def feed_items(soup: BeautifulSoup) -> list[dict]:
    """RSS / Atom / RDF items."""
    items = []
    for tag in soup.find_all(["item", "entry"]):
        entry: dict[str, Any] = {}
        for child in tag.find_all(recursive=False):
            key = child.name
            if key == "link":
                value = child.get("href") or _clean(child.get_text())
            else:
                value = _clean(child.get_text(" ", strip=True))
            if not value:
                continue
            if key in entry:
                if not isinstance(entry[key], list):
                    entry[key] = [entry[key]]
                entry[key].append(value)
            else:
                entry[key] = value
        if entry:
            items.append(entry)
    return items


def build_record(url: str, status: int, markup: bytes,
                 content_type: str) -> dict[str, Any]:
    """Full structured record for one fetched page."""
    xml = "xml" in content_type or "rss" in content_type or "atom" in content_type
    soup = make_soup(markup, xml=xml)
    head = head_data(soup)
    record: dict[str, Any] = {
        "url": url,
        "status": status,
        "content_type": content_type,
        "title": head["title"],
        "description": head["description"],
        "canonical": normalize(head["canonical"] or "", url),
        "lang": head["lang"],
        "feed_items": feed_items(soup),
        "structure": structure(soup, url),
        "tables": tables(soup),
        "links": links(soup, url),
        "images": images(soup, url),
        "text": None if feed_items(soup) or is_xml(soup) else text_of(soup),
        "meta": head["meta"],
        "assets": head["links"],
    }
    return record


def records_from_html(markup: bytes, base: str = "",
                      content_type: str = "") -> list[dict]:
    """Used by the offline/self-test path when there is no live URL."""
    return [build_record(base, 200, markup, content_type)]
