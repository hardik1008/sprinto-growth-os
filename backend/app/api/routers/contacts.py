"""Decision-makers (Agent 6) and their email addresses (Agent 7)."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB, Admin, Member, Operator, request_context
from app.integrations.runtime import get_email_finders, get_email_verifier
from app.models import (
    Company,
    CompanyStatus,
    Contact,
    ContactRank,
    ContactVerification,
    EmailStatus,
)
from app.services.audit import RequestContext, record_audit
from app.services.people.discovery import find_email

router = APIRouter(prefix="/contacts", tags=["contacts"])

EMAIL_STATUS_HELP = {
    "not_searched": "Not searched yet",
    "not_found": "No address found by the connected providers",
    "verified": "Reported deliverable by the verification provider (not a guarantee the mailbox exists)",
    "risky": "Provider flagged the address as risky (e.g. personal webmail)",
    "catch_all": "Domain accepts all addresses, so this one cannot be confirmed",
    "unknown": "Provider could not determine deliverability",
    "invalid": "Provider reported the address as undeliverable",
    "suppressed": "On the suppression list — will never be contacted",
}


def contact_dict(c: Contact, company: Company | None = None) -> dict:
    d = {
        "id": str(c.id), "company_id": str(c.company_id), "full_name": c.full_name, "title": c.title,
        "role_category": c.role_category, "seniority": c.seniority, "sources": c.sources,
        "linkedin_url": c.linkedin_url, "score": float(c.score), "score_breakdown": c.score_breakdown,
        "rank": c.rank, "rank_reason": c.rank_reason, "email": c.email, "email_status": c.email_status,
        "email_status_help": EMAIL_STATUS_HELP[c.email_status.value], "email_source": c.email_source,
        "email_checked_at": c.email_checked_at, "selected_by_human": c.selected_by is not None,
        "created_at": c.created_at,
    }
    if company is not None:
        d["company"] = {"id": str(company.id), "domain": company.domain, "display_name": company.display_name,
                        "status": company.status}
    return d


def current_contacts(db, company_id: uuid.UUID) -> list[Contact]:
    order = {ContactRank.primary: 0, ContactRank.alternative: 1, ContactRank.rejected: 2}
    rows = db.scalars(select(Contact).where(Contact.company_id == company_id, Contact.is_current)).all()
    return sorted(rows, key=lambda c: (order[c.rank], -c.score))


@router.get("")
def list_contacts(
    member: Member, db: DB,
    rank: ContactRank | None = Query(default=None),
    email_status: EmailStatus | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
) -> dict:
    stmt = (select(Contact, Company).join(Company, Company.id == Contact.company_id)
            .where(Contact.workspace_id == member.workspace_id, Contact.is_current))
    if rank:
        stmt = stmt.where(Contact.rank == rank)
    if email_status:
        stmt = stmt.where(Contact.email_status == email_status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(stmt.order_by(Contact.rank, Contact.score.desc()).limit(limit)).all()
    counts = dict(db.execute(select(Contact.rank, func.count()).where(
        Contact.workspace_id == member.workspace_id, Contact.is_current).group_by(Contact.rank)).all())
    return {"total": total, "counts": {k.value: v for k, v in counts.items()},
            "items": [contact_dict(c, co) for c, co in rows]}


def _get(db, member, contact_id: uuid.UUID) -> Contact:
    c = db.scalar(select(Contact).where(Contact.id == contact_id, Contact.workspace_id == member.workspace_id))
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found")
    return c


@router.get("/{contact_id}")
def get_contact(contact_id: uuid.UUID, member: Member, db: DB) -> dict:
    c = _get(db, member, contact_id)
    checks = db.scalars(select(ContactVerification).where(ContactVerification.contact_id == c.id)
                        .order_by(ContactVerification.checked_at.desc())).all()
    return {**contact_dict(c, db.get(Company, c.company_id)), "verifications": [
        {"provider": v.provider, "operation": v.operation, "email": v.email, "raw_status": v.raw_status,
         "mapped_status": v.mapped_status, "checks": v.checks, "error": v.error, "checked_at": v.checked_at}
        for v in checks]}


@router.post("/{contact_id}/find-email")
def find_contact_email(contact_id: uuid.UUID, member: Operator, db: DB,
                       ctx: RequestContext = Depends(request_context)) -> dict:
    c = _get(db, member, contact_id)
    if not c.is_current:
        raise HTTPException(status.HTTP_409_CONFLICT, "This contact was replaced by a newer discovery run")
    if c.rank == ContactRank.rejected:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Rejected contacts are not searched: {c.rank_reason}")
    finders = get_email_finders(db, member.workspace_id)
    if not finders:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "No email finder is connected. Add Hunter or Apollo on the Integrations page.")
    company = db.get(Company, c.company_id)
    note = find_email(db, c, company, finders, get_email_verifier(db, member.workspace_id))
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="contact.email_searched",
                 entity_type="contact", entity_id=c.id, after={"status": c.email_status.value, "note": note}, ctx=ctx)
    db.commit()
    return {**contact_dict(c, company), "note": note}


class MakePrimary(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/{contact_id}/make-primary")
def make_primary(contact_id: uuid.UUID, body: MakePrimary, member: Operator, db: DB,
                 ctx: RequestContext = Depends(request_context)) -> dict:
    """A person overrides the agent's choice. Contacts whose employment or identity failed cannot be chosen."""
    c = _get(db, member, contact_id)
    if not c.is_current:
        raise HTTPException(status.HTTP_409_CONFLICT, "This contact was replaced by a newer discovery run")
    employment = next((r["score"] for r in c.score_breakdown if r["key"] == "current_employment"), 0)
    identity = next((r["score"] for r in c.score_breakdown if r["key"] == "identity_confidence"), 0)
    if employment == 0 or identity < 3:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Cannot be primary: {c.rank_reason}")
    old = db.scalar(select(Contact).where(Contact.company_id == c.company_id, Contact.is_current,
                                          Contact.rank == ContactRank.primary).with_for_update())
    if old is not None and old.id != c.id:
        old.rank, old.rank_reason = ContactRank.alternative, "Replaced as primary by a reviewer"
    c.rank, c.rank_reason, c.selected_by = ContactRank.primary, f"Chosen by a reviewer: {body.reason}", member.user_id
    company = db.get(Company, c.company_id)
    if company.status == CompanyStatus.contact_not_found:
        company.status = CompanyStatus.needs_review
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="contact.made_primary",
                 entity_type="contact", entity_id=c.id,
                 before={"primary": str(old.id) if old else None}, after={"primary": str(c.id), "reason": body.reason},
                 ctx=ctx)
    db.commit()
    return contact_dict(c, company)


class EraseIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)
    confirm_name: str = Field(min_length=1, max_length=200)


@router.post("/{contact_id}/erase")
def erase(contact_id: uuid.UUID, body: EraseIn, member: Admin, db: DB,
          ctx: RequestContext = Depends(request_context)) -> dict:
    """Right to erasure: removes the person's data everywhere; keeps their address only on the suppression list."""
    from app.services.retention import ERASED, erase_contact, erase_workspace_contact

    c = erase_workspace_contact(db, member.workspace_id, contact_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found")
    if c.full_name == ERASED:
        raise HTTPException(status.HTTP_409_CONFLICT, "This contact has already been erased")
    if body.confirm_name.strip().casefold() != c.full_name.strip().casefold():
        raise HTTPException(status.HTTP_409_CONFLICT, "Type the contact's full name exactly to confirm")
    stats = erase_contact(db, c, body.reason)
    # The audit entry records that an erasure happened and what was touched — not who the person was.
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="contact.erased",
                 entity_type="contact", entity_id=c.id, after={"reason": body.reason, **stats.as_dict()}, ctx=ctx)
    db.commit()
    return {"id": str(c.id), "erased": True, **stats.as_dict()}
