"""Evidence validation (Agent 3) — deterministic checks on what the model extracted."""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from decimal import Decimal

MIN_EXCERPT_CHARS = 12
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
                         " ": " ", "−": "-"})
_ELLIPSIS = re.compile(r"\s*(?:\.\.\.|…)\s*")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES).lower()
    return " ".join(text.split())


def verify_excerpt(excerpt: str, source_text: str) -> bool:
    """True if the excerpt occurs verbatim (modulo whitespace, case and typographic quotes) in the source.
    An excerpt elided with '...' must have each part present, in order."""
    parts = [normalize(p) for p in _ELLIPSIS.split(excerpt) if normalize(p)]
    if not parts or sum(len(p) for p in parts) < MIN_EXCERPT_CHARS:
        return False
    hay = normalize(source_text)
    pos = 0
    for part in parts:
        idx = hay.find(part, pos)
        if idx < 0:
            return False
        pos = idx + len(part)
    return True


def parse_claim_date(value: str | None) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    for fmt, n in (("%Y-%m-%d", 10), ("%Y-%m", 7), ("%Y", 4)):
        try:
            dt = datetime.strptime(value[:n], fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
        if dt > datetime.now(UTC):
            return None  # a date in the future is not a publication date
        return dt
    return None


def freshness_days(published_at: datetime | None, now: datetime | None = None) -> int | None:
    if published_at is None:
        return None
    return max(0, ((now or datetime.now(UTC)) - published_at).days)


def confidence(reliability: Decimal, *, verified: bool, stale: bool, inference: bool) -> Decimal:
    """confidence = reliability × freshness_factor × verbatim_factor (docs/07 §5)."""
    rel = min(reliability, Decimal("0.25")) if inference else reliability
    value = rel * (Decimal("0.5") if stale else Decimal(1)) * (Decimal(1) if verified else Decimal("0.25"))
    return value.quantize(Decimal("0.001"))


def dedupe_key(claim: str, excerpt: str) -> str:
    return normalize(excerpt) or normalize(claim)
