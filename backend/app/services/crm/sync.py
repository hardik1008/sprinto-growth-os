"""Delivers CRM outbox events in order per company, with exponential backoff and a retry limit."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.integrations.providers.crm import CrmError
from app.models import CrmEvent, CrmEventStatus, CrmLink

MAX_ATTEMPTS = 5


@dataclass
class FlushStats:
    sent: int = 0
    retrying: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)


def _link(db: Session, ws_id, provider: str, entity_type: str, entity_id) -> CrmLink | None:
    return db.scalar(select(CrmLink).where(CrmLink.workspace_id == ws_id, CrmLink.provider == provider,
                                           CrmLink.entity_type == entity_type, CrmLink.entity_id == entity_id))


def _save(db: Session, ws_id, provider: str, entity_type: str, entity_id, external_id: str) -> None:
    if _link(db, ws_id, provider, entity_type, entity_id) is None:
        db.add(CrmLink(workspace_id=ws_id, provider=provider, entity_type=entity_type, entity_id=entity_id,
                       external_id=external_id))
        db.flush()


def deliver(db: Session, e: CrmEvent, crm) -> dict:
    p = e.payload
    ws = e.workspace_id
    link = _link(db, ws, crm.key, "company", e.company_id)
    company_ext = crm.upsert_company(link.external_id if link else None, p["company"])
    _save(db, ws, crm.key, "company", e.company_id, company_ext)
    person_ext = None
    if p.get("contact") and e.contact_id:
        plink = _link(db, ws, crm.key, "contact", e.contact_id)
        person_ext = crm.upsert_person(plink.external_id if plink else None, company_ext, p["contact"])
        _save(db, ws, crm.key, "contact", e.contact_id, person_ext)
    out = {"company": company_ext, "person": person_ext}
    stage = crm.stages.get(e.kind)
    if stage:
        olink = _link(db, ws, crm.key, "opportunity", e.company_id)
        opp = crm.upsert_opportunity(olink.external_id if olink else None, company_ext, person_ext,
                                     f"{p['company']['name']} — Sprinto intro", stage)
        _save(db, ws, crm.key, "opportunity", e.company_id, opp)
        out.update(opportunity=opp, stage=stage)
    details = "\n".join(f"- {k.replace('_', ' ')}: {v}" for k, v in (p.get("details") or {}).items() if v)
    out["note"] = crm.add_note(company_ext, f"Growth OS: {p['event']}",
                               f"{p['event']} ({p['occurred_at'][:16].replace('T', ' ')} UTC)"
                               + (f"\n\n{details}" if details else ""))
    return out


def flush(db: Session, workspace_id, crm, limit: int = 50, now: datetime | None = None) -> FlushStats:
    now = now or datetime.now(UTC)
    stats = FlushStats()
    events = list(db.scalars(select(CrmEvent).where(
        CrmEvent.workspace_id == workspace_id, CrmEvent.status == CrmEventStatus.pending,
        or_(CrmEvent.next_attempt_at.is_(None), CrmEvent.next_attempt_at <= now))
        .order_by(CrmEvent.created_at).limit(limit).with_for_update(skip_locked=True)))
    blocked: set = set()  # a company whose earlier event failed waits, so stages never go backwards
    for e in events:
        if e.company_id in blocked:
            continue
        e.provider, e.attempts = crm.key, e.attempts + 1
        try:
            e.response_summary = deliver(db, e, crm)
            e.status, e.sent_at, e.last_error, e.next_attempt_at = CrmEventStatus.sent, now, None, None
            stats.sent += 1
        except CrmError as exc:
            e.last_error = str(exc)[:1000]
            blocked.add(e.company_id)
            if exc.retryable and e.attempts < MAX_ATTEMPTS:
                e.next_attempt_at = now + timedelta(minutes=2 ** e.attempts)
                stats.retrying += 1
            else:
                e.status = CrmEventStatus.failed
                stats.failed += 1
            stats.errors.append(e.last_error)
        db.commit()
    return stats
