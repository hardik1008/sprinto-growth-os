"""Milestone 6: meeting rules, offering times, booking, cancellations, invitation responses, CRM outbox and Twenty.
Google Calendar and Twenty are in-memory fakes; fixtures never reach the application database."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.db.session import get_sessionmaker
from app.integrations.providers.crm import CrmError, TwentyCRM
from app.integrations.providers.google import GoogleError
from app.models import CrmEvent, CrmLink, Meeting
from app.services.crm.sync import flush
from app.services.outreach.replies import ReplyOut
from app.services.scheduling.rules import (
    MeetingRules,
    format_slot,
    free_slots,
    slot_problems,
)
from app.services.scheduling.service import check_responses
from tests.test_drafting import ready  # noqa: F401
from tests.test_outreach import FakeMailer, FakeReplyLLM, _sent, _sync, _ws_id

IST = MeetingRules().zone
SAT = datetime(2026, 12, 12, 6, 0, tzinfo=UTC)  # Saturday 11:30 IST


def ist(d, h, m=0):
    return datetime(2026, 12, d, h, m, tzinfo=IST).astimezone(UTC)


# ---------------------------------------------------------------- rules
def test_rules_working_days_hours_notice_and_no_back_to_back():
    r = MeetingRules()
    assert slot_problems(ist(14, 11), r, [], SAT) == []
    assert "Not a working day (Monday–Friday)" in slot_problems(ist(13, 11), r, [], SAT)  # Sunday
    assert any("Outside 10:00–18:00" in p for p in slot_problems(ist(14, 9, 30), r, [], SAT))
    assert any("Outside" in p for p in slot_problems(ist(14, 17, 45), r, [], SAT))  # would end 18:15
    assert any("Less than 12 hours" in p for p in slot_problems(ist(14, 11), r, [], ist(14, 8)))
    busy = [(ist(14, 11, 30), ist(14, 12))]
    assert slot_problems(ist(14, 11), r, busy, SAT) == ["Back to back with another meeting (needs 15 min gap)"]
    assert slot_problems(ist(14, 11, 30), r, busy, SAT) == ["The calendar is busy then"]
    assert slot_problems(ist(14, 12, 30), r, busy, SAT) == []
    # a zero buffer setting still keeps a 5-minute gap
    assert slot_problems(ist(14, 11), MeetingRules(buffer_minutes=0), busy, SAT)


def test_free_slots_spread_over_days_and_avoid_busy():
    r = MeetingRules()
    slots = free_slots(r, [], SAT)
    assert [format_slot(s, r) for s in slots] == ["Monday 14 December, 11:00–11:30 IST",
                                                  "Tuesday 15 December, 11:00–11:30 IST",
                                                  "Wednesday 16 December, 11:00–11:30 IST"]
    busy = [(ist(14, 10), ist(14, 18))]  # Monday fully booked
    assert all(s.astimezone(IST).weekday() != 0 for s in free_slots(r, busy, SAT))
    assert free_slots(r, [(ist(1, 0), ist(31, 0))], SAT) == []


# ---------------------------------------------------------------- fakes
class FakeCalendar(FakeMailer):
    def __init__(self):
        super().__init__()
        self.busy: list = []
        self.events: dict[str, dict] = {}
        self.fail_insert: GoogleError | None = None
        self.deleted: list[str] = []
        self.created = 0

    def freebusy(self, start, end, tz):
        return [b for b in self.busy if b[0] < end and start < b[1]]

    def insert_event(self, event, request_id):
        self.created += 1
        eid = f"ev{self.created}"
        self.events[eid] = {**event, "id": eid, "hangoutLink": "https://meet.google.com/abc-defg-hij",
                            "htmlLink": f"https://calendar.google.com/event?eid={eid}"}
        if self.fail_insert:
            raise self.fail_insert  # the event exists but the answer was lost
        return self.events[eid]

    def find_event(self, key):
        return next((e for e in self.events.values()
                     if e["extendedProperties"]["private"]["sgos_key"] == key), None)

    def get_event(self, eid):
        return self.events[eid]

    def delete_event(self, eid):
        self.deleted.append(eid)
        self.events.pop(eid, None)


@pytest.fixture
def cal(monkeypatch):
    c = FakeCalendar()
    for mod in ("outreach", "drafts", "meetings"):
        monkeypatch.setattr(f"app.api.routers.{mod}.get_google", lambda db, ws: c)
    return c


def _reply_llm(label="meeting_request", quote="Tuesday works", accepted=None):
    return FakeReplyLLM(ReplyOut(label=label, confidence=0.95, rationale="r", evidence_quotes=[quote],
                                 return_date=None, referral_name=None, referral_email=None, proposed_times=[],
                                 accepted_slot=accepted))


def _interested(client, ready, cal):  # noqa: F811
    cid, did, tid = _sent(client, ready, cal)
    cal.reply("t1", "Sounds useful, happy to talk.")
    _sync(client, cal, _reply_llm("interested", "happy to talk"))
    assert client.get(f"/api/threads/{tid}").json()["status"] == "interested"
    return cid, tid


# ---------------------------------------------------------------- scheduling flow
def test_offer_times_accept_and_book(client, ready, cal):  # noqa: F811
    cid, tid = _interested(client, ready, cal)
    s = client.get(f"/api/threads/{tid}/slots").json()
    assert len(s["slots"]) == 3 and s["rules"]["timezone"] == "Asia/Kolkata" and s["proposal"] is None

    r = client.post(f"/api/threads/{tid}/propose-times")
    assert r.status_code == 200, r.text
    d = client.get(f"/api/drafts/{r.json()['draft_id']}").json()
    v = d["versions"][0]
    assert d["kind"] == "scheduling" and d["status"] == "needs_review" and v["subject"].startswith("Re: ")
    for slot in s["slots"]:
        assert f"- {slot['label']}" in v["body_text"]
    # asking again while the offer waits for approval returns the same draft
    assert client.post(f"/api/threads/{tid}/propose-times").json()["draft_id"] == d["id"]

    client.post(f"/api/drafts/{d['id']}/approve", json={"version_id": v["id"]})
    r = client.post(f"/api/drafts/{d['id']}/send")
    assert r.status_code == 200, r.text
    assert cal.sent[-1][1] == "t1"  # in the same Gmail thread
    p = client.get(f"/api/threads/{tid}/slots").json()["proposal"]
    assert p["status"] == "sent"

    cal.reply("t1", "Tuesday works for me.", mid="acc1")
    _sync(client, cal, _reply_llm(accepted=2))
    p = client.get(f"/api/threads/{tid}/slots").json()["proposal"]
    assert p["status"] == "accepted" and p["accepted_slot"] == 2

    start = p["slots"][1]["start"]
    r = client.post(f"/api/threads/{tid}/meetings", json={"start": start})
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["status"] == "booked" and m["meet_link"].startswith("https://meet.google.com/")
    ev = cal.events["ev1"]
    assert ev["attendees"][0]["email"] == "rahul@example.com" and ev["start"]["timeZone"] == "Asia/Kolkata"
    t = client.get(f"/api/threads/{tid}").json()
    assert t["status"] == "meeting_booked" and all(f["status"] == "cancelled" for f in t["follow_ups"])
    assert client.get(f"/api/companies/{cid}").json()["status"] == "meeting_booked"
    # double click: same meeting, one event
    again = client.post(f"/api/threads/{tid}/meetings", json={"start": start})
    assert again.json()["id"] == m["id"] and len(cal.events) == 1
    up = client.get("/api/meetings").json()
    assert [x["id"] for x in up["items"]] == [m["id"]] and up["proposals"] == []
    kinds = [e["kind"] for e in client.get("/api/crm/outbox").json()["items"]]
    assert sorted(kinds) == ["contacted", "meeting_booked", "replied", "replied"]


def test_booking_rechecks_the_calendar_and_rules(client, ready, cal):  # noqa: F811
    cid, tid = _interested(client, ready, cal)
    start = datetime.fromisoformat(client.get(f"/api/threads/{tid}/slots").json()["slots"][0]["start"])
    cal.busy.append((start + timedelta(minutes=35), start + timedelta(minutes=60)))  # 5 min after it ends
    r = client.post(f"/api/threads/{tid}/meetings", json={"start": start.isoformat()})
    assert r.status_code == 409 and "Back to back" in r.json()["detail"]
    sat = start
    while sat.astimezone(IST).weekday() != 5:
        sat += timedelta(days=1)
    r = client.post(f"/api/threads/{tid}/meetings", json={"start": sat.isoformat()})
    assert r.status_code == 409 and "working day" in r.json()["detail"]
    r = client.post(f"/api/threads/{tid}/meetings", json={"start": "2026-12-20T11:00:00"})
    assert r.status_code == 422
    assert cal.events == {}


def test_interrupted_booking_is_found_not_duplicated(client, ready, cal):  # noqa: F811
    cid, tid = _interested(client, ready, cal)
    start = client.get(f"/api/threads/{tid}/slots").json()["slots"][0]["start"]
    cal.fail_insert = GoogleError("Could not reach Google: ReadTimeout", retryable=True)
    r = client.post(f"/api/threads/{tid}/meetings", json={"start": start})
    assert r.status_code == 200 and r.json()["status"] == "booked" and len(cal.events) == 1


def test_cancel_meeting_and_declined_invitation(client, ready, cal):  # noqa: F811
    cid, tid = _interested(client, ready, cal)
    slots = client.get(f"/api/threads/{tid}/slots").json()["slots"]
    m = client.post(f"/api/threads/{tid}/meetings", json={"start": slots[0]["start"]}).json()
    r = client.post(f"/api/meetings/{m['id']}/cancel", json={"reason": "They asked to move it"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled" and cal.deleted == ["ev1"]
    assert client.get(f"/api/threads/{tid}").json()["status"] == "interested"

    m2 = client.post(f"/api/threads/{tid}/meetings", json={"start": slots[1]["start"]}).json()
    eid = next(iter(cal.events))
    cal.events[eid]["attendees"][0]["responseStatus"] = "declined"
    db = get_sessionmaker()()
    assert check_responses(db, _ws_id(client), cal) == 1
    assert db.get(Meeting, m2["id"]).status == "declined"
    db.close()
    assert client.get(f"/api/threads/{tid}").json()["status"] == "needs_attention"
    kinds = {e["kind"] for e in client.get("/api/crm/outbox").json()["items"]}
    assert {"meeting_cancelled", "meeting_declined"} <= kinds


def test_no_times_for_opted_out_thread(client, ready, cal):  # noqa: F811
    cid, did, tid = _sent(client, ready, cal)
    cal.reply("t1", "Unsubscribe")
    _sync(client, cal)
    r = client.post(f"/api/threads/{tid}/propose-times")
    assert r.status_code == 409 and "opted out" in r.json()["detail"]


def test_meeting_settings(client, owner):
    r = client.put("/api/workspace/meetings", json={"timezone": "Asia/Kolkata", "day_start": "10:00",
                                                    "day_end": "18:00", "buffer_minutes": 20})
    assert r.status_code == 200 and r.json()["buffer_minutes"] == 20
    assert client.put("/api/workspace/meetings", json={"buffer_minutes": 0}).status_code == 422
    assert client.put("/api/workspace/meetings", json={"timezone": "Mars/Base"}).status_code == 422
    assert client.put("/api/workspace/meetings", json={"day_start": "18:00", "day_end": "10:00"}).status_code == 422


# ---------------------------------------------------------------- CRM
class FakeCrm:
    key = "twenty"
    stages = {"contacted": "NEW", "replied": "SCREENING", "meeting_booked": "MEETING"}

    def __init__(self):
        self.calls: list[tuple] = []
        self.fail: CrmError | None = None

    def upsert_company(self, ext, c):
        if self.fail:
            raise self.fail
        self.calls.append(("company", ext, c["domain"]))
        return ext or "c1"

    def upsert_person(self, ext, company_id, p):
        self.calls.append(("person", ext, p["email"]))
        return ext or "p1"

    def upsert_opportunity(self, ext, company_id, person_id, name, stage):
        self.calls.append(("opportunity", ext, stage))
        return ext or "o1"

    def add_note(self, company_id, title, md):
        self.calls.append(("note", title))
        return "n"


def test_crm_outbox_delivers_in_order_with_links_and_retries(client, ready, cal):  # noqa: F811
    cid, tid = _interested(client, ready, cal)
    ws = _ws_id(client)
    out = client.get("/api/crm/outbox").json()
    assert not out["connected"] and out["counts"] == {"pending": 2}  # waits for a CRM; nothing dropped
    crm = FakeCrm()
    db = get_sessionmaker()()
    crm.fail = CrmError("Twenty 503", retryable=True)
    st = flush(db, ws, crm)
    assert st.retrying == 1 and st.sent == 0  # the company's second event waits behind the first
    e = db.scalar(select(CrmEvent).where(CrmEvent.kind == "contacted"))
    assert e.attempts == 1 and e.next_attempt_at > datetime.now(UTC)
    crm.fail = None
    st = flush(db, ws, crm, now=datetime.now(UTC) + timedelta(hours=1))
    assert st.sent == 2
    assert [c for c in crm.calls if c[0] == "opportunity"] == [("opportunity", None, "NEW"),
                                                               ("opportunity", "o1", "SCREENING")]
    assert ("company", "c1", "example.com") in crm.calls  # second event reused the link
    assert db.scalar(select(CrmLink).where(CrmLink.entity_type == "company")).external_id == "c1"
    # a permanent error fails the event; a person can retry it
    db.add(CrmEvent(workspace_id=ws, company_id=e.company_id, kind="opted_out", payload=e.payload,
                    status="pending", idempotency_key="x" * 64))
    db.commit()
    crm.fail = CrmError("Twenty 400: bad field")
    assert flush(db, ws, crm).failed == 1
    failed = db.scalar(select(CrmEvent).where(CrmEvent.status == "failed"))
    db.close()
    r = client.post(f"/api/crm/events/{failed.id}/retry")
    assert r.status_code == 200 and r.json()["status"] == "pending"


def test_twenty_adapter_request_shapes():
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.method, req.url.path, req.url.params.get("filter"), json.loads(req.content or b"null")))
        assert req.headers["authorization"] == "Bearer key"
        if req.method == "GET":
            return httpx.Response(200, json={"data": {"companies": []}})
        if req.url.path.endswith("/companies"):
            return httpx.Response(201, json={"data": {"createCompany": {"id": "cid-1", "name": "Acme"}}})
        if req.url.path.endswith("/opportunities"):
            return httpx.Response(201, json={"data": {"createOpportunity": {"id": "opp-1"}}})
        if req.url.path.endswith("/notes"):
            return httpx.Response(201, json={"data": {"createNote": {"id": "note-1"}}})
        return httpx.Response(201, json={"data": {"createNoteTarget": {"id": "nt-1"}}})

    t = TwentyCRM({"base_url": "https://crm.example.com/", "api_key": "key"},
                  http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert t.upsert_company(None, {"name": "Acme", "domain": "acme.example"}) == "cid-1"
    assert seen[0][:2] == ("GET", "/rest/companies") and "acme.example" in seen[0][2]
    assert seen[1][3]["domainName"]["primaryLinkUrl"] == "https://acme.example"
    assert t.upsert_opportunity(None, "cid-1", None, "Acme — Sprinto intro", "MEETING") == "opp-1"
    assert seen[-1][3] == {"stage": "MEETING", "name": "Acme — Sprinto intro", "companyId": "cid-1"}
    assert t.add_note("cid-1", "Growth OS: Intro call booked", "x") == "note-1"
    assert seen[-1][3] == {"noteId": "note-1", "companyId": "cid-1"}

    bad = TwentyCRM({"base_url": "https://crm.example.com", "api_key": "key"},
                    http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503, text="down"))))
    with pytest.raises(CrmError) as exc:
        bad.upsert_company("cid-1", {"name": "Acme", "domain": "acme.example"})
    assert exc.value.retryable



def test_analytics_empty_workspace_has_no_made_up_numbers(client, owner):
    a = client.get("/api/analytics").json()
    assert all(step["value"] == 0 for step in a["funnel"])
    assert all(v is None for v in a["rates"].values())  # nothing to divide by: shown as "—", never 0%
    assert a["weekly"] == [] and a["campaigns"] == [] and a["spend"] == []
    assert client.get("/api/analytics?days=3").status_code == 422


def test_analytics_counts_a_real_flow(client, ready, cal):  # noqa: F811
    cid, tid = _interested(client, ready, cal)
    start = client.get(f"/api/threads/{tid}/slots").json()["slots"][0]["start"]
    assert client.post(f"/api/threads/{tid}/meetings", json={"start": start}).status_code == 200
    a = client.get("/api/analytics").json()
    f = {s["key"]: s["value"] for s in a["funnel"]}
    assert f["sent"] == 1 and f["replied"] == 1 and f["positive"] == 1 and f["meeting"] == 1
    assert f["companies"] >= 1 and f["approved"] == 1
    assert a["rates"]["reply"] == 1.0 and a["rates"]["meeting"] == 1.0
    assert sum(w["sent"] for w in a["weekly"]) >= 1 and sum(w["meetings"] for w in a["weekly"]) == 1
    assert a["drafting"]["approved"] >= 1
