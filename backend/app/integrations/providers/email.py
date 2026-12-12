"""Email discovery and verification adapters (Agent 7).

Statuses are mapped conservatively. A provider's "valid" becomes `verified`, which the UI explains as "reported
deliverable by <provider>" — never as proof that a mailbox exists. Addresses are never guessed from name patterns.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import httpx

from app.integrations.base import ProviderResult, UsageInfo

TIMEOUT = httpx.Timeout(30.0, connect=8.0)


@dataclass
class FoundEmail:
    email: str | None
    raw_status: str | None  # provider's own wording
    status: str | None  # mapped EmailStatus value, or None if the finder made no statement
    checks: dict = field(default_factory=dict)


HUNTER_VERIFY_MAP = {"valid": "verified", "invalid": "invalid", "accept_all": "catch_all", "webmail": "risky",
                     "disposable": "invalid", "unknown": "unknown"}
APOLLO_STATUS_MAP = {"verified": "verified", "unavailable": None}


def _split(full_name: str) -> tuple[str, str]:
    parts = [p for p in full_name.replace(",", " ").split() if p]
    if len(parts) < 2:
        return (parts[0] if parts else ""), ""
    return parts[0], parts[-1]


class HunterEmail:
    """Hunter Email Finder + Email Verifier (https://hunter.io/api-documentation/v2)."""

    key = "hunter"

    def __init__(self, cfg: dict[str, str]):
        self.api_key = cfg["api_key"]

    def _get(self, path: str, params: dict) -> httpx.Response | str:
        try:
            return httpx.get(f"https://api.hunter.io/v2/{path}", params={**params, "api_key": self.api_key},
                             timeout=TIMEOUT)
        except httpx.HTTPError as exc:
            return f"Hunter request failed: {type(exc).__name__}"

    def find(self, *, full_name: str, domain: str) -> ProviderResult[FoundEmail]:
        first, last = _split(full_name)
        if not first or not last:
            return ProviderResult(False, self.key, error="Hunter needs a first and last name")
        resp = self._get("email-finder", {"domain": domain, "first_name": first, "last_name": last})
        if isinstance(resp, str):
            return ProviderResult(False, self.key, error=resp, retryable=True)
        usage = UsageInfo("email_find", {"requests": 1}, None)
        if resp.status_code == 404:
            return ProviderResult(True, self.key, data=FoundEmail(None, "not_found", None), usage=usage)
        if resp.status_code != 200:
            return ProviderResult(False, self.key, error=_hunter_error(resp), usage=usage,
                                  retryable=resp.status_code in (429, 500, 502, 503))
        data = resp.json().get("data") or {}
        email = data.get("email")
        verification = (data.get("verification") or {}).get("status")
        return ProviderResult(True, self.key, usage=usage, data=FoundEmail(
            email=email.lower() if email else None, raw_status=verification,
            status=HUNTER_VERIFY_MAP.get(verification) if verification else None,
            checks={"score": data.get("score"), "sources": len(data.get("sources") or [])}))

    def verify(self, email: str) -> ProviderResult[FoundEmail]:
        resp = self._get("email-verifier", {"email": email})
        if isinstance(resp, str):
            return ProviderResult(False, self.key, error=resp, retryable=True)
        usage = UsageInfo("email_verify", {"requests": 1}, None)
        if resp.status_code == 202:  # verification still running at Hunter's side
            return ProviderResult(True, self.key, usage=usage,
                                  data=FoundEmail(email, "pending", "unknown", {"note": "Verification still in progress"}))
        if resp.status_code != 200:
            return ProviderResult(False, self.key, error=_hunter_error(resp), usage=usage,
                                  retryable=resp.status_code in (429, 500, 502, 503))
        data = resp.json().get("data") or {}
        raw = data.get("status")
        return ProviderResult(True, self.key, usage=usage, data=FoundEmail(
            email=email, raw_status=raw, status=HUNTER_VERIFY_MAP.get(raw or "", "unknown"),
            checks={k: data.get(k) for k in ("result", "score", "mx_records", "smtp_server", "smtp_check",
                                             "accept_all", "block", "gibberish", "disposable", "webmail")}))


def _hunter_error(resp: httpx.Response) -> str:
    try:
        errors = resp.json().get("errors") or []
        detail = "; ".join(e.get("details", "") for e in errors if isinstance(e, dict))
    except ValueError:
        detail = ""
    return f"Hunter returned HTTP {resp.status_code}" + (f": {detail[:200]}" if detail else "")


class ApolloEmail:
    """Apollo People Enrichment (people/match). Availability and credit use depend on the Apollo plan."""

    key = "apollo"

    def __init__(self, cfg: dict[str, str]):
        self.api_key = cfg["api_key"]

    def find(self, *, full_name: str, domain: str) -> ProviderResult[FoundEmail]:
        first, last = _split(full_name)
        try:
            resp = httpx.post("https://api.apollo.io/api/v1/people/match",
                              headers={"x-api-key": self.api_key, "Cache-Control": "no-cache"},
                              json={"first_name": first, "last_name": last, "domain": domain,
                                    "reveal_personal_emails": False}, timeout=TIMEOUT)
        except httpx.HTTPError as exc:
            return ProviderResult(False, self.key, error=f"Apollo request failed: {type(exc).__name__}", retryable=True)
        usage = UsageInfo("email_find", {"requests": 1}, None)
        if resp.status_code != 200:
            return ProviderResult(False, self.key, error=f"Apollo returned HTTP {resp.status_code}", usage=usage,
                                  retryable=resp.status_code in (429, 500, 502, 503))
        person = resp.json().get("person") or {}
        email = person.get("email")
        org_domain = ((person.get("organization") or {}).get("primary_domain") or "").lower()
        if email and org_domain and org_domain != domain:
            # Apollo matched someone at a different company: do not use it.
            return ProviderResult(True, self.key, usage=usage,
                                  data=FoundEmail(None, "different_company", None, {"matched_domain": org_domain}))
        raw = person.get("email_status")
        return ProviderResult(True, self.key, usage=usage, data=FoundEmail(
            email=email.lower() if email else None, raw_status=raw,
            status=APOLLO_STATUS_MAP.get(raw or "", "unknown") if email else None))


EMAIL_FINDERS = {"hunter": HunterEmail, "apollo": ApolloEmail}
EMAIL_VERIFIERS = {"hunter": HunterEmail}
