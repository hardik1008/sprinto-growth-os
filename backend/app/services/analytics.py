"""Analytics computed on request from the workspace's own records. Nothing is estimated, sampled or filled in:
a rate whose denominator is zero is returned as null and the UI shows it as "—"."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from statistics import mean

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Approval,
    Campaign,
    CampaignCompany,
    Company,
    Contact,
    ContactRank,
    DraftKind,
    DraftVersion,
    EmailDraft,
    EmailMessage,
    EmailStatus,
    EmailThread,
    IcpAssessment,
    Meeting,
    MeetingStatus,
    MessageDirection,
    MessageStatus,
    ReplyClassification,
    ReplyLabel,
    ThreadStatus,
    UsageRecord,
)

NOT_A_REPLY = {ReplyLabel.bounce, ReplyLabel.auto_reply, ReplyLabel.out_of_office}
POSITIVE = {ReplyLabel.interested, ReplyLabel.meeting_request}
BOOKED = {MeetingStatus.booked}


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


def _week(dt: datetime) -> str:
    monday = (dt - timedelta(days=dt.weekday())).date()
    return monday.isoformat()


def _latest_labels(db: Session, ws: uuid.UUID, since: datetime) -> dict[uuid.UUID, tuple[uuid.UUID, ReplyLabel]]:
    """Latest classification of each inbound message received since `since`: message id → (thread id, label)."""
    rows = db.execute(
        select(EmailMessage.id, EmailMessage.thread_id, ReplyClassification.label, ReplyClassification.created_at)
        .join(ReplyClassification, ReplyClassification.message_id == EmailMessage.id)
        .where(EmailMessage.workspace_id == ws, EmailMessage.direction == MessageDirection.inbound,
               EmailMessage.occurred_at >= since)
        .order_by(ReplyClassification.created_at)).all()
    out: dict = {}
    for mid, tid, label, _ in rows:
        out[mid] = (tid, label)
    return out


def compute(db: Session, ws: uuid.UUID, days: int = 90, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    since = now - timedelta(days=days)

    # ------------------------------------------------ qualification funnel (companies added in the window)
    companies = db.scalars(select(Company.id).where(Company.workspace_id == ws, Company.created_at >= since)).all()
    cids = set(companies)
    latest_icp: dict[uuid.UUID, IcpAssessment] = {}
    if cids:
        for a in db.scalars(select(IcpAssessment).where(IcpAssessment.company_id.in_(cids))
                            .order_by(IcpAssessment.company_id, IcpAssessment.version)):
            latest_icp[a.company_id] = a
    icp = Counter(a.decision.value for a in latest_icp.values())
    primary = db.execute(select(Contact.company_id, Contact.email_status).where(
        Contact.workspace_id == ws, Contact.company_id.in_(cids), Contact.is_current,
        Contact.rank == ContactRank.primary)).all() if cids else []
    with_contact = {c for c, _ in primary}
    verified = {c for c, s in primary if s == EmailStatus.verified}
    approved_first = db.scalar(
        select(func.count(func.distinct(EmailDraft.id))).join(DraftVersion, DraftVersion.draft_id == EmailDraft.id)
        .join(Approval, Approval.draft_version_id == DraftVersion.id)
        .where(EmailDraft.workspace_id == ws, EmailDraft.kind == DraftKind.first_touch, Approval.approved_at >= since))

    # ------------------------------------------------ outreach outcomes (threads started in the window)
    threads = db.scalars(select(EmailThread).where(EmailThread.workspace_id == ws, EmailThread.created_at >= since)).all()
    tids = {t.id for t in threads}
    labels = _latest_labels(db, ws, since)
    replied_threads = {tid for tid, label in labels.values() if tid in tids and label not in NOT_A_REPLY}
    positive_threads = {tid for tid, label in labels.values() if tid in tids and label in POSITIVE}
    meetings = db.scalars(select(Meeting).where(Meeting.workspace_id == ws, Meeting.created_at >= since)).all()
    booked = [m for m in meetings if m.status in BOOKED]
    meeting_threads = {m.thread_id for m in booked if m.thread_id in tids}
    sent = len(threads)
    opted = sum(1 for t in threads if t.status == ThreadStatus.opted_out)
    bounced = sum(1 for t in threads if t.status == ThreadStatus.bounced)
    funnel = [
        {"key": "companies", "label": "Companies added", "value": len(cids)},
        {"key": "researched", "label": "Researched and scored", "value": len(latest_icp)},
        {"key": "qualified", "label": "Qualified (ICP ≥ 80)", "value": icp.get("qualified", 0)},
        {"key": "contact", "label": "Decision-maker found", "value": len(with_contact)},
        {"key": "verified", "label": "Verified email", "value": len(verified)},
        {"key": "approved", "label": "First email approved", "value": approved_first or 0},
        {"key": "sent", "label": "First email sent", "value": sent},
        {"key": "replied", "label": "Replied", "value": len(replied_threads)},
        {"key": "positive", "label": "Interested", "value": len(positive_threads)},
        {"key": "meeting", "label": "Meeting booked", "value": len(meeting_threads)},
    ]

    # ------------------------------------------------ weekly activity
    weeks = defaultdict(lambda: {"sent": 0, "replies": 0, "meetings": 0})
    for (at,) in db.execute(select(EmailMessage.occurred_at).where(
            EmailMessage.workspace_id == ws, EmailMessage.direction == MessageDirection.outbound,
            EmailMessage.status == MessageStatus.sent, EmailMessage.occurred_at >= since)):
        weeks[_week(at)]["sent"] += 1
    replies_by_msg = {mid for mid, (_, label) in labels.items() if label not in NOT_A_REPLY}
    if replies_by_msg:
        for (at,) in db.execute(select(EmailMessage.occurred_at).where(EmailMessage.id.in_(replies_by_msg))):
            weeks[_week(at)]["replies"] += 1
    for m in booked:
        weeks[_week(m.created_at)]["meetings"] += 1
    weekly = [{"week": k, **v} for k, v in sorted(weeks.items())]

    # ------------------------------------------------ drafting quality
    approved_versions = db.execute(
        select(DraftVersion, EmailDraft.kind).join(Approval, Approval.draft_version_id == DraftVersion.id)
        .join(EmailDraft, EmailDraft.id == DraftVersion.draft_id)
        .where(EmailDraft.workspace_id == ws, Approval.approved_at >= since, Approval.revoked_at.is_(None),
               EmailDraft.kind != DraftKind.scheduling)).all()
    first_attempts = db.scalars(
        select(DraftVersion.quality_score).join(EmailDraft, EmailDraft.id == DraftVersion.draft_id)
        .where(EmailDraft.workspace_id == ws, DraftVersion.author == "agent", DraftVersion.version_no == 1,
               DraftVersion.created_at >= since, DraftVersion.quality_score.is_not(None))).all()
    scores = [float(v.quality_score) for v, _ in approved_versions if v.quality_score is not None]
    drafting = {
        "approved": len(approved_versions),
        "approved_unedited": sum(1 for v, _ in approved_versions if v.author == "agent"),
        "edit_rate": _rate(sum(1 for v, _ in approved_versions if v.author == "human"), len(approved_versions)),
        "avg_approved_quality": round(mean(scores), 1) if scores else None,
        "avg_first_attempt_quality": round(mean(float(s) for s in first_attempts), 1) if first_attempts else None,
        "approved_with_override": sum(1 for v, _ in approved_versions if v.hard_failures),
    }

    # ------------------------------------------------ campaigns
    camp_rows = db.execute(select(Campaign.id, Campaign.name, CampaignCompany.company_id)
                           .join(CampaignCompany, CampaignCompany.campaign_id == Campaign.id)
                           .where(Campaign.workspace_id == ws, Campaign.created_at >= since)).all()
    by_campaign: dict = defaultdict(lambda: {"name": "", "companies": set()})
    for cid, name, company_id in camp_rows:
        by_campaign[cid]["name"] = name
        by_campaign[cid]["companies"].add(company_id)
    all_threads_by_company = defaultdict(set)
    for t in threads:
        all_threads_by_company[t.company_id].add(t.id)
    icp_all = {}
    camp_companies = {c for v in by_campaign.values() for c in v["companies"]}
    if camp_companies:
        for a in db.scalars(select(IcpAssessment).where(IcpAssessment.company_id.in_(camp_companies))
                            .order_by(IcpAssessment.company_id, IcpAssessment.version)):
            icp_all[a.company_id] = a.decision.value
    campaigns = []
    for cid, v in by_campaign.items():
        cos = v["companies"]
        th = {t for c in cos for t in all_threads_by_company.get(c, ())}
        campaigns.append({"id": str(cid), "name": v["name"], "companies": len(cos),
                          "qualified": sum(1 for c in cos if icp_all.get(c) == "qualified"),
                          "sent": len(th), "replied": len(th & replied_threads),
                          "meetings": len(th & meeting_threads)})
    campaigns.sort(key=lambda x: -x["companies"])

    # ------------------------------------------------ provider spend
    spend = [{"provider": p, "calls": n, "cost_usd": float(c) if c is not None else None, "estimated": bool(e)}
             for p, n, c, e in db.execute(
                 select(UsageRecord.provider, func.count(), func.sum(UsageRecord.cost_usd),
                        func.bool_or(UsageRecord.cost_is_estimate))
                 .where(UsageRecord.workspace_id == ws, UsageRecord.created_at >= since)
                 .group_by(UsageRecord.provider).order_by(func.count().desc()))]

    return {
        "days": days, "since": since, "generated_at": now,
        "funnel": funnel,
        "rates": {"reply": _rate(len(replied_threads), sent), "positive": _rate(len(positive_threads), sent),
                  "meeting": _rate(len(meeting_threads), sent), "bounce": _rate(bounced, sent),
                  "opt_out": _rate(opted, sent),
                  "qualification": _rate(icp.get("qualified", 0), len(latest_icp))},
        "outcomes": {"opted_out": opted, "bounced": bounced},
        "icp_decisions": dict(icp),
        "reply_labels": dict(Counter(label.value for tid, label in labels.values())),
        "weekly": weekly, "drafting": drafting, "campaigns": campaigns, "spend": spend,
    }
