"""SSRF-safe page fetcher (Agent 2, docs/08-security-privacy.md).

Guarantees for every hop (including each redirect):
* only http/https, default ports, no credentials in the URL;
* host must not be an IP literal or name in a private, loopback, link-local, reserved or multicast range;
* if the host resolves locally, *every* resolved address must be globally routable;
* if it cannot be resolved locally and an egress proxy is configured, the request goes to the proxy, which
  resolves the name (production deployments must give the worker such a proxy that blocks private ranges);
* at most 5 redirects, 20 s timeout, body capped at `research_max_bytes`, HTML/plain text only;
* robots.txt is honoured for our user agent.

Residual risk (documented): DNS answers can change between our check and the connection (rebinding).
The egress proxy is the control for that in production.
"""

from __future__ import annotations

import ipaddress
import os
import socket
import time
import urllib.robotparser
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from app.core.config import get_settings

ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home", ".corp", ".intranet")
MAX_REDIRECTS = 5
TIMEOUT = httpx.Timeout(20.0, connect=8.0)


class FetchBlocked(Exception):
    """The URL is not allowed to be fetched (policy), as opposed to a network failure."""


@dataclass
class FetchResult:
    url: str
    final_url: str | None
    status: int | None
    html: str | None
    content_type: str | None
    truncated: bool
    error: str | None
    elapsed_ms: int

    @property
    def ok(self) -> bool:
        return self.error is None and self.status is not None and 200 <= self.status < 300 and bool(self.html)


def _proxy_configured() -> bool:
    return any(os.environ.get(k) for k in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"))


def _ip_is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def check_url(url: str, *, resolver=socket.getaddrinfo, proxy_configured: bool | None = None) -> None:
    """Raise FetchBlocked if the URL must not be fetched."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise FetchBlocked(f"scheme '{parts.scheme}' not allowed")
    if parts.username or parts.password:
        raise FetchBlocked("credentials in URL not allowed")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise FetchBlocked("missing host")
    try:
        port = parts.port
    except ValueError as exc:
        raise FetchBlocked("invalid port") from exc
    if port not in (None, 80, 443):
        raise FetchBlocked(f"port {port} not allowed")
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal = None
    if literal is not None:
        raise FetchBlocked("IP-address URLs are not fetched")
    if host == "localhost" or host.endswith(BLOCKED_SUFFIXES) or "." not in host:
        raise FetchBlocked(f"host '{host}' is not a public name")
    try:
        infos = resolver(host, port or (443 if parts.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        if proxy_configured if proxy_configured is not None else _proxy_configured():
            return  # the egress proxy resolves and enforces its own address policy
        raise FetchBlocked(f"could not resolve '{host}'") from None
    for info in infos:
        addr = ipaddress.ip_address(info[4][0].split("%")[0])
        if not _ip_is_public(addr):
            raise FetchBlocked(f"'{host}' resolves to a non-public address")


class Fetcher:
    """One instance per research run: shares a client and a robots.txt cache."""

    def __init__(self, *, transport: httpx.BaseTransport | None = None, resolver=socket.getaddrinfo,
                 proxy_configured: bool | None = None):
        s = get_settings()
        self.user_agent = s.research_user_agent
        self.max_bytes = s.research_max_bytes
        self.resolver = resolver
        self.proxy_configured = proxy_configured
        self.client = httpx.Client(
            follow_redirects=False, timeout=TIMEOUT, transport=transport,
            # English first: some sites pick a language by geolocation, which garbles titles and dates.
            headers={"User-Agent": self.user_agent, "Accept": "text/html,application/xhtml+xml;q=0.9,text/plain;q=0.8",
                     "Accept-Language": "en-US,en;q=0.9"},
        )
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> "Fetcher":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _check(self, url: str) -> None:
        check_url(url, resolver=self.resolver, proxy_configured=self.proxy_configured)

    def _robots_allows(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            parser: urllib.robotparser.RobotFileParser | None = None
            try:
                self._check(origin + "/robots.txt")
                resp = self.client.get(origin + "/robots.txt")
                if resp.status_code == 200 and len(resp.content) < 512_000:
                    parser = urllib.robotparser.RobotFileParser()
                    parser.parse(resp.text.splitlines())
            except (httpx.HTTPError, FetchBlocked):
                parser = None  # unavailable robots.txt → no restrictions published
            self._robots[origin] = parser
        parser = self._robots[origin]
        return parser is None or parser.can_fetch(self.user_agent, url)

    def fetch(self, url: str) -> FetchResult:
        start = time.perf_counter()

        def done(**kw) -> FetchResult:
            base = dict(url=url, final_url=None, status=None, html=None, content_type=None, truncated=False, error=None)
            base.update(kw)
            return FetchResult(**base, elapsed_ms=int((time.perf_counter() - start) * 1000))

        current = url
        try:
            for _ in range(MAX_REDIRECTS + 1):
                self._check(current)
                if not self._robots_allows(current):
                    return done(final_url=current, error="Disallowed by the site's robots.txt")
                with self.client.stream("GET", current) as resp:
                    if resp.is_redirect:
                        location = resp.headers.get("location")
                        if not location:
                            return done(final_url=current, status=resp.status_code, error="Redirect without location")
                        current = urljoin(current, location)
                        continue
                    ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                    if resp.status_code >= 400:
                        return done(final_url=current, status=resp.status_code, content_type=ctype,
                                    error=f"HTTP {resp.status_code}")
                    if ctype and not ctype.startswith(ALLOWED_CONTENT_TYPES):
                        return done(final_url=current, status=resp.status_code, content_type=ctype,
                                    error=f"Unsupported content type {ctype}")
                    chunks, size, truncated = [], 0, False
                    for chunk in resp.iter_bytes():
                        size += len(chunk)
                        if size > self.max_bytes:
                            chunks.append(chunk[: len(chunk) - (size - self.max_bytes)])
                            truncated = True
                            break
                        chunks.append(chunk)
                    raw = b"".join(chunks)
                    encoding = resp.encoding or "utf-8"
                    try:
                        html = raw.decode(encoding, errors="replace")
                    except LookupError:
                        html = raw.decode("utf-8", errors="replace")
                    return done(final_url=str(resp.url), status=resp.status_code, html=html, content_type=ctype,
                                truncated=truncated)
            return done(final_url=current, error="Too many redirects")
        except FetchBlocked as exc:
            return done(final_url=current, error=f"Blocked by fetch policy: {exc}")
        except httpx.TimeoutException:
            return done(final_url=current, error="Timed out")
        except httpx.HTTPError as exc:
            return done(final_url=current, error=f"Network error: {type(exc).__name__}")
