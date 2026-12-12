"""Provider adapter framework (ADR-0006).

Every external provider is described by a `ProviderDescriptor` and implements a real health check.
Capability interfaces (Protocols) are defined here so pipelines depend on capabilities, not vendors.
Failures are always returned as explicit errors — adapters never fabricate data.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Any, Generic, Protocol, TypeVar


class Capability(StrEnum):
    llm = "llm"
    web_search = "web_search"
    web_extraction = "web_extraction"
    company_enrichment = "company_enrichment"
    person_discovery = "person_discovery"
    email_discovery = "email_discovery"
    email_verification = "email_verification"
    mail = "mail"
    calendar = "calendar"
    crm = "crm"


@dataclass(frozen=True)
class ConfigField:
    key: str
    label: str
    secret: bool = False
    required: bool = True
    placeholder: str | None = None
    help: str | None = None


@dataclass(frozen=True)
class ProviderDescriptor:
    key: str
    name: str
    capabilities: tuple[Capability, ...]
    description: str
    fields: tuple[ConfigField, ...]
    docs_url: str
    cost_note: str
    licence: str
    health_check_note: str
    # None when the adapter for this provider is scheduled for a later milestone.
    available_from_milestone: int = 1
    health_check: Callable[[dict[str, str]], "HealthResult"] | None = None
    default_priority: int = 100
    oauth: bool = False  # connected through an OAuth consent after the client fields are saved


@dataclass
class UsageInfo:
    operation: str
    units: dict[str, Any] = field(default_factory=dict)
    cost_usd: Decimal | None = None
    cost_is_estimate: bool = True


@dataclass
class HealthResult:
    ok: bool
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    latency_ms: int | None = None
    usage: UsageInfo | None = None


T = TypeVar("T")


@dataclass
class ProviderResult(Generic[T]):
    """Uniform result envelope for capability calls (used from Milestone 2)."""

    ok: bool
    provider: str
    data: T | None = None
    error: str | None = None
    retryable: bool = False
    usage: UsageInfo | None = None


def timed(fn: Callable[[], HealthResult]) -> HealthResult:
    start = time.perf_counter()
    result = fn()
    result.latency_ms = int((time.perf_counter() - start) * 1000)
    return result


# ---------------------------------------------------------------- capability interfaces
@dataclass(frozen=True)
class SearchHit:
    url: str
    title: str
    snippet: str
    published_at: str | None = None


class WebSearchProvider(Protocol):
    key: str

    def search(self, query: str, *, max_results: int = 6, topic: str = "general") -> ProviderResult[list[SearchHit]]: ...


@dataclass(frozen=True)
class ExtractedPage:
    url: str
    final_url: str
    status: int
    title: str | None
    text: str
    published_at: str | None
    method: str


class WebExtractor(Protocol):
    key: str

    def extract(self, url: str) -> ProviderResult[ExtractedPage]: ...


class LLMProvider(Protocol):
    key: str

    def structured(self, *, system: str, prompt: str, schema: type, task: str) -> ProviderResult[Any]: ...
    model: str


class EmailFinder(Protocol):
    key: str

    def find(self, *, full_name: str, domain: str) -> ProviderResult[dict]: ...


class EmailVerifier(Protocol):
    key: str

    def verify(self, email: str) -> ProviderResult[dict]: ...
