"""HTML → readable text, metadata and in-site links. Content is untrusted data throughout."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlsplit

import trafilatura

MAX_TEXT_CHARS = 60_000


@dataclass
class PageContent:
    text: str
    title: str | None
    site_name: str | None
    published_at: datetime | None
    links: list[tuple[str, str]] = field(default_factory=list)  # (absolute url, anchor text)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._text).split())[:120]))
            self._href = None


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y"):
        try:
            return datetime.strptime(value[: len(datetime.now().strftime(fmt))], fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def extract_page(html: str, base_url: str) -> PageContent:
    text = trafilatura.extract(html, url=base_url, include_comments=False, include_tables=True,
                               favor_recall=True, deduplicate=True) or ""
    if len(text) < 200:  # thin pages (e.g. JS-heavy homepages): fall back to all visible text
        fallback = trafilatura.html2txt(html) or ""
        if len(fallback) > len(text):
            text = fallback
    text = re.sub(r"[ \t]+", " ", text).strip()[:MAX_TEXT_CHARS]
    # Dates only from explicit markup (not guessed from body text, which would mis-date evergreen pages).
    meta = trafilatura.extract_metadata(html, default_url=base_url, extensive=False)
    parser = _LinkParser()
    try:
        parser.feed(html)
    except Exception:  # malformed HTML: keep whatever links were parsed
        pass
    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    for href, label in parser.links:
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        absolute = urldefrag(urljoin(base_url, href))[0]
        if urlsplit(absolute).scheme in ("http", "https") and absolute not in seen:
            seen.add(absolute)
            links.append((absolute, label))
    return PageContent(
        text=text,
        title=(meta.title if meta else None),
        site_name=(meta.sitename if meta else None),
        published_at=_parse_date(meta.date if meta else None),
        links=links,
    )
