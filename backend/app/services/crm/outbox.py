"""Agent 15, CRM: a transactional outbox.

Pipeline changes write a CRM event in the same database transaction, so the CRM can never miss one or receive one
that did not happen. A worker delivers them in order per company, with retries. Events wait (pending) while no CRM
is connected; nothing is invented for the CRM — every field comes from our own records.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company, Contact, CrmEvent, CrmEventStatus, IcpAssessment

KINDS = {
    "contacted": "First email sent",
    "replied": "Positive reply",
    "not_interested": "Declined",
    "opted_out": "Opted out",
    "bounced": "Email bounced",
    "meeting_booked": "Intro call booked",
    "meeting_cancelled": "Intro call cancelled",
    "meeting_declined": "Invitation declined",
}


def _snapshot(db: Session, company: Company, contact: Contact | None) -> dict:
    icp = db.scalar(select(IcpAssessment).where(IcpAssessment.company_id == company.id)
                    .order_by(IcpAssessment.version.desc()).limit(1))
    return {
        "company": {"id": str(company.id), "name": company.display_name or company.domain, "domain": company.domain,
                    "icp_score": float(icp.total_score) if icp else None,
                    "icp_decision": icp.decision.value if icp else None},
        "contact": None if contact is None else {
            "id": str(contact.id), "full_name": contact.full_name, "title": contact.title, "email": contact.email,
            "linkedin_url": contact.linkedin_url},
    }


def emit(db: Session, *, company: Company, contact: Contact | None, kind: str, key: str,
         details: dict | None = None) -> CrmEvent | None:
    """Queue one CRM event. `key` identifies the real-world occurrence, so the same change is queued once."""
    assert kind in KINDS, kind
    ikey = hashlib.sha256(f"{company.workspace_id}:{kind}:{key}".encode()).hexdigest()
    if db.scalar(select(CrmEvent.id).where(CrmEvent.idempotency_key == ikey)):
        return None
    e = CrmEvent(workspace_id=company.workspace_id, company_id=company.id, contact_id=contact.id if contact else None,
                 kind=kind, status=CrmEventStatus.pending, idempotency_key=ikey,
                 payload={**_snapshot(db, company, contact), "event": KINDS[kind], "details": details or {},
                          "occurred_at": datetime.now(UTC).isoformat()})
    db.add(e)
    return e
