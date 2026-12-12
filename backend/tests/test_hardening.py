"""Milestone 7 hardening: rate limits, security headers, retention and the right to erasure."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.core.ratelimit import limiter
from app.db.session import get_sessionmaker
from app.models import (
    CompanyEvidence,
    Contact,
    EmailMessage,
    EmailThread,
    ResearchDocument,
    Suppression,
    UsageRecord,
)
from app.services.retention import ERASED, purge
from tests.test_drafting import ready  # noqa: F401
from tests.test_meetings import _interested, cal  # noqa: F401


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"


def test_write_and_expensive_rate_limits(client, owner, monkeypatch):
    monkeypatch.setattr(limiter, "_redis_url", None)  # local counters keep the test independent of Redis state
    limiter.reset()
    monkeypatch.setattr(limiter, "limits", {"write": 3, "expensive": 0})
    codes = [client.post("/api/workspace/suppressions", json={"domain": f"d{i}.example.com"}).status_code
             for i in range(4)]
    assert codes[:3] != [429] * 3 and codes[3] == 429
    limiter.reset()
    monkeypatch.setattr(limiter, "limits", {"write": 0, "expensive": 2})
    codes = [client.post("/api/learning/recompute").status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    r = client.post("/api/learning/recompute")
    assert r.status_code == 429 and 0 < int(r.headers["retry-after"]) <= 60
    # reads are never limited
    assert client.get("/api/learning").status_code == 200
    limiter.reset()


def test_purge_drops_old_page_text_but_keeps_evidence(client, ready):  # noqa: F811
    db = get_sessionmaker()()
    old = datetime.now(UTC) - timedelta(days=400)
    db.execute(update(ResearchDocument).values(retrieved_at=old))
    db.add(UsageRecord(workspace_id=db.scalar(select(Contact.workspace_id).limit(1)), provider="x", operation="y",
                       status="ok", created_at=old))
    evidence_before = db.scalar(select(CompanyEvidence.id).limit(1))
    db.commit()
    stats = purge(db)
    assert stats.research_texts >= 1 and stats.usage_rows == 1
    assert db.scalar(select(ResearchDocument.id).where(ResearchDocument.body_text.is_not(None))) is None
    assert evidence_before is None or db.get(CompanyEvidence, evidence_before) is not None
    db.close()


def test_erasure_removes_the_person_everywhere_and_keeps_them_suppressed(client, ready, cal):  # noqa: F811
    cid, tid = _interested(client, ready, cal)
    db = get_sessionmaker()()
    t = db.get(EmailThread, __import__("uuid").UUID(tid))
    contact = db.get(Contact, t.contact_id)
    name, address = contact.full_name, contact.email
    db.close()

    r = client.post(f"/api/contacts/{contact.id}/erase", json={"reason": "Asked to be forgotten", "confirm_name": "x"})
    assert r.status_code == 409
    r = client.post(f"/api/contacts/{contact.id}/erase", json={"reason": "Asked to be forgotten", "confirm_name": name})
    assert r.status_code == 200, r.text
    assert r.json()["messages"] >= 2 and r.json()["suppressed"] is True

    db = get_sessionmaker()()
    c = db.get(Contact, contact.id)
    assert c.full_name == ERASED and c.email is None and c.sources == [] and not c.is_current
    msgs = db.scalars(select(EmailMessage).where(EmailMessage.thread_id == t.id)).all()
    assert all(m.body_text == ERASED for m in msgs)
    assert all(address not in (m.from_email + m.to_email) for m in msgs)
    assert db.get(EmailThread, t.id).status.value == "closed"
    from app.services.outreach.common import hashed_address, is_suppressed

    # Only a hash of the address is kept, and it still blocks them.
    assert db.scalar(select(Suppression).where(Suppression.email == address.lower())) is None
    assert db.scalar(select(Suppression).where(Suppression.email == hashed_address(address))) is not None
    assert is_suppressed(db, c.workspace_id, address.upper())
    assert client.post("/api/workspace/suppressions", json={"email": address}).status_code == 409
    db.close()
    detail = client.get(f"/api/threads/{tid}").text
    assert name not in detail and address not in detail
    assert client.post(f"/api/contacts/{contact.id}/erase",
                       json={"reason": "again", "confirm_name": ERASED}).status_code == 409
    audit = client.get("/api/audit?action=contact.erased").text
    assert name not in audit and address not in audit


def test_erasure_flag_does_not_unlock_ordinary_edits(client, ready):  # noqa: F811
    import pytest
    from sqlalchemy import text

    from app.models import DraftVersion
    from tests.test_drafting import _draft, _setup_outreach

    _setup_outreach(client)
    _draft(client, *ready)
    db = get_sessionmaker()()
    v = db.scalar(select(DraftVersion).limit(1))
    db.execute(text("SET LOCAL sgos.erasure = 'on'"))
    with pytest.raises(Exception, match="immutable"):
        db.execute(update(DraftVersion).where(DraftVersion.id == v.id).values(body_text="something else"))
    db.rollback()
    db.close()


def test_other_workspace_sees_and_touches_nothing(client, ready, cal, monkeypatch):  # noqa: F811
    from app.core import config
    from app.models import CrmEvent, LearningRule, Meeting
    from tests.conftest import register

    cid, tid = _interested(client, ready, cal)
    start = client.get(f"/api/threads/{tid}/slots").json()["slots"][0]["start"]
    mid = client.post(f"/api/threads/{tid}/meetings", json={"start": start}).json()["id"]
    did = client.get(f"/api/threads/{tid}").json()["messages"][0].get("draft_id") or \
        client.get("/api/drafts").json()["items"][0]["id"]
    db = get_sessionmaker()()
    contact_id = db.get(EmailThread, __import__("uuid").UUID(tid)).contact_id
    crm_id = db.scalar(select(CrmEvent.id).limit(1))
    db.close()

    monkeypatch.setattr(config.get_settings(), "allow_open_registration", True)
    client.post("/api/auth/logout")
    register(client, email="other@example.com", workspace="Other")
    for path in (f"/api/companies/{cid}", f"/api/drafts/{did}", f"/api/threads/{tid}", f"/api/threads/{tid}/slots",
                 f"/api/contacts/{contact_id}"):
        assert client.get(path).status_code == 404, path
    for path, body in ((f"/api/meetings/{mid}/cancel", {"reason": "not mine"}),
                       (f"/api/threads/{tid}/meetings", {"start": start}),
                       (f"/api/drafts/{did}/send", None),
                       (f"/api/contacts/{contact_id}/erase", {"reason": "not mine", "confirm_name": "x"}),
                       (f"/api/crm/events/{crm_id}/retry", None)):
        r = client.post(path, json=body) if body is not None else client.post(path)
        assert r.status_code == 404, (path, r.status_code)
    assert client.get("/api/threads").json()["items"] == []
    assert client.get("/api/meetings?scope=all").json()["items"] == []
    assert client.get("/api/crm/outbox").json()["items"] == []
    assert client.get("/api/learning").json()["rules"] == []
    assert all(s["value"] == 0 for s in client.get("/api/analytics").json()["funnel"])
    db = get_sessionmaker()()
    assert db.get(Meeting, __import__("uuid").UUID(mid)).status.value == "booked"
    assert db.scalar(select(LearningRule.id).limit(1)) is None
    db.close()
