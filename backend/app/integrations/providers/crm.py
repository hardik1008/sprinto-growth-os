"""Twenty CRM adapter (REST API, https://twenty.com/developers).

Upserts the company (matched by domain), the contact (matched by email) and one opportunity per company whose stage
follows the outreach pipeline, and adds a note per event as an activity log. Default Twenty opportunity stages are
used (NEW, SCREENING, MEETING); a workspace whose stages differ can rename them in the integration settings.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.integrations.base import HealthResult, timed

TIMEOUT = httpx.Timeout(20.0, connect=10.0)
DEFAULT_STAGES = {"contacted": "NEW", "replied": "SCREENING", "meeting_booked": "MEETING",
                  "meeting_cancelled": "SCREENING", "meeting_declined": "SCREENING"}


class CrmError(Exception):
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def _first_record(data: Any) -> dict | None:
    """Twenty wraps records as {"data": {"<operation>": {...}}} or {"data": {"<plural>": [...]}}."""
    if isinstance(data, dict):
        if "id" in data and isinstance(data["id"], str):
            return data
        for v in data.values():
            r = _first_record(v)
            if r:
                return r
    if isinstance(data, list):
        for v in data:
            r = _first_record(v)
            if r:
                return r
    return None


class TwentyCRM:
    key = "twenty"

    def __init__(self, cfg: dict[str, str], http: httpx.Client | None = None):
        self.base = (cfg.get("base_url") or "").rstrip("/")
        self.api_key = cfg.get("api_key", "")
        try:
            self.stages = {**DEFAULT_STAGES, **json.loads(cfg.get("stage_map") or "{}")}
        except ValueError:
            self.stages = dict(DEFAULT_STAGES)
        self._http = http or httpx.Client(timeout=TIMEOUT)

    def _req(self, method: str, path: str, **kw) -> Any:
        try:
            r = self._http.request(method, f"{self.base}/rest/{path}",
                                   headers={"Authorization": f"Bearer {self.api_key}"}, **kw)
        except httpx.HTTPError as exc:
            raise CrmError(f"Could not reach Twenty: {exc.__class__.__name__}", retryable=True) from exc
        if r.status_code >= 400:
            raise CrmError(f"Twenty {method} {path.split('?')[0]} → {r.status_code}: {r.text[:300]}",
                           retryable=r.status_code in (408, 429, 500, 502, 503, 504))
        return r.json() if r.content else {}

    def _find(self, obj: str, flt: str) -> str | None:
        rec = _first_record(self._req("GET", obj, params={"filter": flt, "limit": 1}).get("data"))
        return rec["id"] if rec else None

    def upsert_company(self, external_id: str | None, c: dict) -> str:
        if external_id:
            self._req("PATCH", f"companies/{external_id}", json={"name": c["name"]})
            return external_id
        found = self._find("companies", f'domainName.primaryLinkUrl[like]:"%{c["domain"]}%"')
        if found:
            return found
        rec = _first_record(self._req("POST", "companies", json={
            "name": c["name"], "domainName": {"primaryLinkUrl": f"https://{c['domain']}"}}))
        if not rec:
            raise CrmError("Twenty did not return the created company")
        return rec["id"]

    def upsert_person(self, external_id: str | None, company_id: str, p: dict) -> str:
        first, _, last = p["full_name"].partition(" ")
        body = {"name": {"firstName": first, "lastName": last}, "jobTitle": p.get("title") or "",
                "companyId": company_id}
        if p.get("email"):
            body["emails"] = {"primaryEmail": p["email"]}
        if p.get("linkedin_url"):
            body["linkedinLink"] = {"primaryLinkUrl": p["linkedin_url"]}
        if external_id:
            self._req("PATCH", f"people/{external_id}", json=body)
            return external_id
        found = self._find("people", f'emails.primaryEmail[eq]:"{p["email"]}"') if p.get("email") else None
        if found:
            return found
        rec = _first_record(self._req("POST", "people", json=body))
        if not rec:
            raise CrmError("Twenty did not return the created person")
        return rec["id"]

    def upsert_opportunity(self, external_id: str | None, company_id: str, person_id: str | None, name: str,
                           stage: str) -> str:
        body: dict = {"stage": stage}
        if external_id:
            self._req("PATCH", f"opportunities/{external_id}", json=body)
            return external_id
        body.update({"name": name, "companyId": company_id})
        if person_id:
            body["pointOfContactId"] = person_id
        rec = _first_record(self._req("POST", "opportunities", json=body))
        if not rec:
            raise CrmError("Twenty did not return the created opportunity")
        return rec["id"]

    def add_note(self, company_id: str, title: str, markdown: str) -> str | None:
        rec = _first_record(self._req("POST", "notes", json={"title": title, "bodyV2": {"markdown": markdown}}))
        if rec:
            self._req("POST", "noteTargets", json={"noteId": rec["id"], "companyId": company_id})
            return rec["id"]
        return None


def check_twenty(cfg: dict[str, str]) -> HealthResult:
    def run() -> HealthResult:
        try:
            TwentyCRM(cfg)._req("GET", "companies", params={"limit": 1})
        except CrmError as exc:
            return HealthResult(False, str(exc))
        return HealthResult(True, "Twenty API key accepted (read one company page; nothing written).")
    return timed(run)


CRM_ADAPTERS = {"twenty": TwentyCRM}
