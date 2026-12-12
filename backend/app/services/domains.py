"""Company-website normalisation (Agent 1 — deterministic part).

Uses the Public Suffix List snapshot bundled with tldextract; network refresh is disabled so
results are deterministic and no outbound call happens during intake (ADR-0015).
"""

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

import tldextract

_extract = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)

# Hosts that are clearly not a company's own website. Rows pointing here are rejected with a reason
# rather than silently "fixed": we cannot know which company the user meant.
NON_COMPANY_DOMAINS = {
    "linkedin.com": "LinkedIn profile/page, not the company website",
    "crunchbase.com": "Crunchbase page, not the company website",
    "facebook.com": "Social profile, not the company website",
    "twitter.com": "Social profile, not the company website",
    "x.com": "Social profile, not the company website",
    "instagram.com": "Social profile, not the company website",
    "youtube.com": "Video page, not the company website",
    "github.com": "Code hosting page, not the company website",
    "google.com": "Search engine URL, not a company website",
    "bit.ly": "URL shortener — paste the destination website instead",
    "medium.com": "Blog platform page, not the company website",
    "angel.co": "Directory page, not the company website",
    "wellfound.com": "Directory page, not the company website",
    "g2.com": "Review site page, not the company website",
}

_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


@dataclass(frozen=True)
class NormalizedDomain:
    domain: str  # registrable domain, e.g. "acme.io"
    website_url: str  # canonical homepage URL, e.g. "https://acme.io"


class InvalidDomain(ValueError):
    pass


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def normalize_website(raw: str) -> NormalizedDomain:
    value = (raw or "").strip().strip("\"'<>").strip()
    if not value:
        raise InvalidDomain("Empty value")
    if any(ch.isspace() for ch in value):
        raise InvalidDomain("Contains whitespace")
    if "@" in value and "://" not in value:
        raise InvalidDomain("Looks like an email address, not a website")

    candidate = value if "://" in value else f"https://{value}"
    try:
        parts = urlsplit(candidate)
    except ValueError as exc:
        raise InvalidDomain("Not a parseable URL") from exc
    if parts.scheme.lower() not in {"http", "https"}:
        raise InvalidDomain(f"Unsupported scheme '{parts.scheme}'")

    try:
        host = (parts.hostname or "").rstrip(".").lower()
    except ValueError as exc:
        raise InvalidDomain("Not a parseable URL") from exc
    if not host:
        raise InvalidDomain("No hostname")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise InvalidDomain("Invalid internationalised hostname") from exc

    if _is_ip(host):
        raise InvalidDomain("IP addresses are not company websites")
    if host == "localhost" or "." not in host:
        raise InvalidDomain("Not a public hostname")
    if len(host) > 253 or not all(_LABEL.match(label) for label in host.split(".")):
        raise InvalidDomain("Hostname contains invalid characters")

    ext = _extract(host)
    if not ext.suffix:
        raise InvalidDomain("Unknown top-level domain (not on the Public Suffix List)")
    if not ext.domain:
        raise InvalidDomain("Hostname is only a public suffix")

    registrable = f"{ext.domain}.{ext.suffix}"
    if registrable in NON_COMPANY_DOMAINS:
        raise InvalidDomain(NON_COMPANY_DOMAINS[registrable])

    return NormalizedDomain(domain=registrable, website_url=f"https://{registrable}")
