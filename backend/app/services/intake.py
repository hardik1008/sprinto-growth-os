"""Agent 1 — Campaign Intake.

Accepts raw rows (from paste/CSV/XLSX), normalises and validates them, deduplicates within the
upload and against the workspace, and persists campaign + companies + links + audit + run timeline
in a single transaction.
"""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ActorType,
    Campaign,
    CampaignCompany,
    CampaignSource,
    CampaignStatus,
    Company,
    CompanyStatus,
    Suppression,
)
from app.services.audit import RequestContext, RunRecorder, record_audit
from app.services.domains import InvalidDomain, normalize_website
from app.services.intake_parsing import RawRow


class IntakeError(ValueError):
    def __init__(self, message: str, report: dict | None = None):
        super().__init__(message)
        self.report = report


@dataclass
class IntakeOutcome:
    campaign: Campaign
    report: dict = field(default_factory=dict)


def run_intake(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    name: str,
    rows: list[RawRow],
    source: CampaignSource,
    source_filename: str | None,
    max_rows: int,
    ctx: RequestContext | None = None,
) -> IntakeOutcome:
    rows = [r for r in rows if r.value.strip()]
    if not rows:
        raise IntakeError("No websites found in the input")
    if len(rows) > max_rows:
        raise IntakeError(f"Too many rows ({len(rows)}). The limit per intake is {max_rows}.")

    campaign = Campaign(
        workspace_id=workspace_id,
        name=name.strip(),
        status=CampaignStatus.draft,
        source=source,
        source_filename=source_filename,
        created_by=user_id,
    )
    db.add(campaign)
    db.flush()

    rec = RunRecorder.start(
        db,
        workspace_id=workspace_id,
        agent="campaign_intake",
        subject_type="campaign",
        subject_id=campaign.id,
        input={"rows": len(rows), "source": source.value, "filename": source_filename},
        triggered_by=user_id,
    )

    accepted: list[dict] = []
    duplicates: list[dict] = []
    invalid: list[dict] = []
    suppressed: list[dict] = []
    seen: dict[str, dict] = {}
    normalized: list[tuple[RawRow, str, str]] = []

    for row in rows:
        try:
            nd = normalize_website(row.value)
        except InvalidDomain as exc:
            invalid.append({"raw": row.value, "row": row.row, "sheet": row.sheet, "reason": str(exc)})
            continue
        if nd.domain in seen:
            duplicates.append(
                {"raw": row.value, "row": row.row, "domain": nd.domain, "reason": "Duplicate within this upload",
                 "first_row": seen[nd.domain]["row"]}
            )
            continue
        seen[nd.domain] = {"row": row.row}
        normalized.append((row, nd.domain, nd.website_url))

    rec.event(
        "decision",
        f"Validated {len(rows)} rows: {len(normalized)} unique valid domains, {len(invalid)} invalid, "
        f"{len(duplicates)} duplicate(s) within upload",
    )

    domains = [d for _, d, _ in normalized]
    suppressed_domains = set(
        db.scalars(
            select(Suppression.domain).where(Suppression.workspace_id == workspace_id, Suppression.domain.in_(domains))
        )
    ) if domains else set()
    existing = {
        c.domain: c
        for c in db.scalars(select(Company).where(Company.workspace_id == workspace_id, Company.domain.in_(domains)))
    } if domains else {}

    new_count = 0
    for row, domain, url in normalized:
        if domain in suppressed_domains:
            suppressed.append({"raw": row.value, "row": row.row, "domain": domain,
                               "reason": "Domain is on the suppression list"})
            continue
        company = existing.get(domain)
        is_new = company is None
        if is_new:
            company = Company(
                workspace_id=workspace_id,
                domain=domain,
                website_url=url,
                status=CompanyStatus.pending,
                first_seen_campaign_id=campaign.id,
            )
            db.add(company)
            db.flush()
            new_count += 1
        db.add(CampaignCompany(
            campaign_id=campaign.id, company_id=company.id, raw_input=row.value, source_row=row.row, added_by=user_id
        ))
        accepted.append({
            "raw": row.value, "row": row.row, "domain": domain, "company_id": str(company.id),
            "existing_in_workspace": not is_new,
        })

    report = {
        "total_rows": len(rows),
        "accepted": accepted,
        "duplicates": duplicates,
        "invalid": invalid,
        "suppressed": suppressed,
        "counts": {
            "accepted": len(accepted),
            "new_companies": new_count,
            "already_in_workspace": len(accepted) - new_count,
            "duplicates": len(duplicates),
            "invalid": len(invalid),
            "suppressed": len(suppressed),
        },
    }
    if not accepted:
        # Nothing usable: abort the whole transaction so no empty campaign is created,
        # but return the per-row reasons to the user.
        raise IntakeError("None of the rows contained a usable company website", report=report)
    campaign.intake_report = report
    rec.succeed(report["counts"], message=f"Intake finished: {len(accepted)} companies linked to campaign")

    record_audit(
        db,
        workspace_id=workspace_id,
        actor_user_id=user_id,
        actor_type=ActorType.user,
        action="campaign.created",
        entity_type="campaign",
        entity_id=campaign.id,
        after={"name": campaign.name, "source": source.value, "filename": source_filename, **report["counts"]},
        ctx=ctx,
    )
    return IntakeOutcome(campaign=campaign, report=report)
