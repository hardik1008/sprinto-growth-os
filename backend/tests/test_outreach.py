"""Milestone 5: guarded sending, mailbox sync, reply classification and actions, follow-ups, Google OAuth.
Gmail is replaced by an in-memory fake; fixtures use example.com / .test addresses and never reach the app database."""

import base64
import re
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from sqlalchemy import select, update

from app.db.session import get_sessionmaker
from app.integrations.base import ProviderResult, UsageInfo
from app.integrations.providers.google import MailMessage
from app.models import (
    Company,
    Contact,
    EmailDraft,
    EmailMessage,
    EmailThread,
    FollowUpTask,
    Suppression,
)
from app.services.outreach.followups import tick
from app.services.outreach.replies import ReplyOut, new_text, rule_classify
from app.services.outreach.sync import sync_workspace
from tests.test_drafting import FakeDraftLLM, _draft, _setup_outreach, ready  # noqa: F401

FOLLOW = ("Hi Rahul,\n\nOne more thought on the GRC security engineer role you are hiring for: that person will "
          "spend their first months collecting evidence by hand unless it is automated. Sprinto automates evidence "
          "collection for SOC 2 and ISO 27001.\n\nWould a 30-minute call be worth it?")


def _now_ms() -> int:
    return int(time.time() * 1000)


class FakeMailer:
    key = "google"

    def __init__(self):
        self.account_email = "me@sender.test"
        self.sent: list[tuple[str, str | None]] = []
        self.threads: dict[str, list[MailMessage]] = {}
        self.search_results: dict[str, list[str]] = {}
        self.messages: dict[str, MailMessage] = {}
        self.fail: str | None = None
        self.crash = False

    def send(self, raw, thread_id=None):
        if self.crash:
            raise RuntimeError("worker died mid-call")
        if self.fail:
            return ProviderResult(False, "google", error=self.fail)
        mime = base64.urlsafe_b64decode(raw).decode()
        n = len(self.sent) + 1
        tid = thread_id or f"t{n}"
        self.sent.append((mime, thread_id))
        rfc = re.search(r"^Message-ID: (.+)$", mime, re.M).group(1).strip()
        self.threads.setdefault(tid, []).append(MailMessage(
            id=f"m{n}", thread_id=tid, rfc_message_id=rfc, from_email=self.account_email, from_name="", to="",
            subject="", date=None, body_text="", label_ids=["SENT"], internal_ms=_now_ms()))
        return ProviderResult(True, "google", data={"id": f"m{n}", "thread_id": tid},
                              usage=UsageInfo("gmail_send", {"messages": 1}))

    def reply(self, tid, body, *, subject="Re: SOC 2", headers=None, from_email="rahul@example.com", mid=None):
        m = MailMessage(id=mid or f"in{len(self.threads.get(tid, [])) + 100}", thread_id=tid, rfc_message_id=None,
                        from_email=from_email, from_name="Rahul", to=self.account_email, subject=subject, date=None,
                        body_text=body, headers=headers or {}, label_ids=["INBOX"], internal_ms=_now_ms())
        self.threads.setdefault(tid, []).append(m)
        return m

    def get_thread(self, tid):
        return list(self.threads.get(tid, []))

    def search(self, q, max_results=25):
        return next((v for k, v in self.search_results.items() if k in q), [])

    def get_message(self, mid):
        return self.messages[mid]


class FakeReplyLLM(FakeDraftLLM):
    def __init__(self, out: ReplyOut | None = None, **kw):
        super().__init__(**kw)
        self.out = out

    def structured(self, *, system, prompt, schema, task):
        if schema is ReplyOut:
            return ProviderResult(True, self.key, data=self.out, usage=UsageInfo(task, {}))
        return super().structured(system=system, prompt=prompt, schema=schema, task=task)


@pytest.fixture
def mailer(monkeypatch):
    m = FakeMailer()
    monkeypatch.setattr("app.api.routers.outreach.get_google", lambda db, ws: m)
    monkeypatch.setattr("app.api.routers.drafts.get_google", lambda db, ws: m)
    return m


def _approved(client, ready, **kw):  # noqa: F811
    cid, q = ready
    _setup_outreach(client)
    if kw:
        client.put("/api/workspace/outreach", json={"sender_name": "Test Sender",
                                                    "opt_out_line": "Reply 'no' and I will not email again.", **kw})
    did = _draft(client, cid, q)
    v = client.get(f"/api/drafts/{did}").json()["versions"][0]
    assert client.post(f"/api/drafts/{did}/approve", json={"version_id": v["id"]}).status_code == 200
    return cid, did


def _sent(client, ready, mailer):  # noqa: F811
    cid, did = _approved(client, ready)
    r = client.post(f"/api/drafts/{did}/send")
    assert r.status_code == 200, r.text
    return cid, did, r.json()["thread_id"]


def _ws_id(client):
    return client.get("/api/auth/me").json()["workspace"]["id"]


def _sync(client, mailer, llm=None):
    db = get_sessionmaker()()
    stats = sync_workspace(db, _ws_id(client), mailer, llm)
    db.close()
    return stats


# ---------------------------------------------------------------- sending
def test_send_requires_approval_then_sends_once(client, ready, mailer):  # noqa: F811
    cid, q = ready
    _setup_outreach(client)
    did = _draft(client, cid, q)
    d = client.get(f"/api/drafts/{did}").json()
    assert not d["send_check"]["ok"] and "Only approved drafts can be sent" in d["send_check"]["reasons"]
    assert client.post(f"/api/drafts/{did}/send").status_code == 409 and mailer.sent == []

    client.post(f"/api/drafts/{did}/approve", json={"version_id": d["versions"][0]["id"]})
    d = client.get(f"/api/drafts/{did}").json()
    assert d["send_check"] == {"ok": True, "reasons": [], "mailbox": "me@sender.test"}
    r = client.post(f"/api/drafts/{did}/send")
    assert r.status_code == 200 and r.json()["status"] == "sent"
    mime = mailer.sent[0][0]
    assert "To: Rahul Mehta <rahul@example.com>" in mime and "List-Unsubscribe: <mailto:me@sender.test" in mime
    assert "From: Test Sender <me@sender.test>" in mime

    # a second click returns the same message and sends nothing
    r2 = client.post(f"/api/drafts/{did}/send")
    assert r2.status_code == 200 and r2.json()["message_id"] == r.json()["message_id"] and len(mailer.sent) == 1

    d = client.get(f"/api/drafts/{did}").json()
    assert d["status"] == "sent" and d["message"]["status"] == "sent"
    t = client.get(f"/api/threads/{r.json()['thread_id']}").json()
    assert t["status"] == "active" and [f["step"] for f in t["follow_ups"]] == [1, 2]
    for f in t["follow_ups"]:  # working days, 10:30 in the workspace time zone (Asia/Kolkata = 05:00 UTC)
        due = datetime.fromisoformat(f["due_at"])
        assert due.weekday() < 5 and (due.hour, due.minute) == (5, 0)
    assert client.get(f"/api/companies/{cid}").json()["status"] == "sent"
    assert "email.sent" in [a["action"] for a in client.get("/api/audit").json()["items"]]
    m = client.get("/api/mailbox").json()
    assert m["connected"] and m["sent_today"] == 1 and m["daily_limit"] == 20


def test_send_refusals(client, ready, mailer, monkeypatch):  # noqa: F811
    cid, did = _approved(client, ready, daily_send_limit=1)
    # suppressed domain
    r = client.post("/api/workspace/suppressions", json={"domain": "example.com"})
    assert r.status_code in (200, 201)
    r = client.post(f"/api/drafts/{did}/send")
    assert r.status_code == 409 and "suppression" in r.json()["detail"]
    client.delete(f"/api/workspace/suppressions/{r_id(client)}")
    # Gmail refuses: nothing sent, row failed, retry allowed
    mailer.fail = "Google API error 400: Invalid To header"
    r = client.post(f"/api/drafts/{did}/send")
    assert r.status_code == 502 and "Invalid To header" in r.json()["detail"]
    assert client.get(f"/api/drafts/{did}").json()["message"]["status"] == "failed"
    mailer.fail = None
    assert client.post(f"/api/drafts/{did}/send").status_code == 200
    # the daily limit (1) is now used up for any other draft
    db = get_sessionmaker()()
    ws = db.get(Company, cid).workspace_id
    from app.models import Workspace
    from app.services.outreach.send import check, sent_today
    assert sent_today(db, db.get(Workspace, ws)) == 1
    draft = db.get(EmailDraft, did)
    draft.status = "approved"  # pretend a second approved draft exists
    assert any("Daily send limit" in r for r in check(db, draft, mailbox="me@sender.test").reasons)
    db.rollback()
    db.close()
    # no mailbox connected
    monkeypatch.setattr("app.api.routers.outreach.get_google", lambda db, ws: None)
    assert "No Google mailbox" in client.post(f"/api/drafts/{did}/send").json()["detail"]


def r_id(client):
    return client.get("/api/workspace/suppressions").json()[0]["id"]


def test_edit_after_approval_blocks_send(client, ready, mailer):  # noqa: F811
    cid, did = _approved(client, ready)
    v = client.get(f"/api/drafts/{did}").json()["versions"][0]
    client.post(f"/api/drafts/{did}/edit", json={"base_version_id": v["id"], "subject": v["subject"],
                                                 "body_text": v["body_text"] + " "})
    r = client.post(f"/api/drafts/{did}/send")
    assert r.status_code == 409 and mailer.sent == []


def test_interrupted_send_is_reconciled_not_resent(client, ready, mailer):  # noqa: F811
    cid, did = _approved(client, ready)
    mailer.crash = True
    with pytest.raises(RuntimeError):
        client.post(f"/api/drafts/{did}/send")
    mailer.crash = False
    r = client.post(f"/api/drafts/{did}/send")
    assert r.status_code == 409 and "outcome is not known" in r.json()["detail"]
    assert mailer.sent == []
    # Gmail did accept it after all: the sync finds it by Message-ID
    db = get_sessionmaker()()
    db.execute(update(EmailMessage).values(occurred_at=datetime.now(UTC) - timedelta(minutes=5)))
    db.commit()
    db.close()
    found = MailMessage(id="gm1", thread_id="gt1", rfc_message_id="<x>", from_email="me@sender.test", from_name="",
                        to="", subject="", date=None, body_text="")
    mailer.messages["gm1"] = found
    mailer.search_results["rfc822msgid:"] = ["gm1"]
    stats = _sync(client, mailer)
    assert stats.reconciled == 1
    d = client.get(f"/api/drafts/{did}").json()
    assert d["status"] == "sent" and d["message"]["status"] == "sent" and d["thread_id"]


# ---------------------------------------------------------------- replies
def test_rules_and_quote_stripping():
    body = "Please remove me from your list.\n\nOn Mon, 1 Dec 2026 at 10:00, Test <me@sender.test> wrote:\n> Hi Rahul"
    assert new_text(body) == "Please remove me from your list."
    mk = lambda body, subject="Re: x", headers=None, frm="a@b.example": EmailMessage(  # noqa: E731
        from_email=frm, subject=subject, body_text=body, headers=headers or {})
    assert rule_classify(mk("x"), "please unsubscribe me").label == "opt_out"
    assert rule_classify(mk("x"), "No thanks").label == "opt_out"
    assert rule_classify(mk("x"), "Thanks, tell me more about pricing") is None
    ooo = rule_classify(mk("x", "Automatic reply: Out of office", {"auto-submitted": "auto-replied"}),
                        "I am on leave until 20 December with limited access to email.")
    assert ooo.label == "out_of_office" and ooo.details["return_date"].endswith("-12-20")
    assert rule_classify(mk("x", "Delivery Status Notification (Failure)", frm="mailer-daemon@googlemail.com"),
                         "").label == "bounce"


def test_opt_out_reply_suppresses_and_stops_everything(client, ready, mailer):  # noqa: F811
    cid, did, tid = _sent(client, ready, mailer)
    mailer.reply("t1", "Please stop emailing me.\n\nOn Mon wrote:\n> Hi Rahul")
    stats = _sync(client, mailer)
    assert stats.inbound == 1
    t = client.get(f"/api/threads/{tid}").json()
    assert t["status"] == "opted_out" and t["label"]["label"] == "opt_out" and t["label"]["classifier"] == "rule"
    assert all(f["status"] == "cancelled" for f in t["follow_ups"])
    db = get_sessionmaker()()
    assert db.scalar(select(Suppression).where(Suppression.email == "rahul@example.com")).reason == "unsubscribe"
    assert db.get(Company, cid).status == "opted_out"
    db.close()
    # a relabel cannot undo it, and a re-sync does not duplicate the message
    r = client.post(f"/api/threads/{tid}/label", json={"label": "interested", "note": "misread"})
    assert r.status_code == 409
    assert _sync(client, mailer).inbound == 0


def test_model_classifies_interested_and_only_verified_quotes_kept(client, ready, mailer):  # noqa: F811
    cid, did, tid = _sent(client, ready, mailer)
    mailer.reply("t1", "Sounds relevant. Could we talk Thursday at 3pm?")
    llm = FakeReplyLLM(ReplyOut(label="meeting_request", confidence=0.9, rationale="Proposes a time",
                                evidence_quotes=["Could we talk Thursday at 3pm?", "I love your product"],
                                return_date=None, referral_name=None, referral_email=None,
                                proposed_times=["Thursday at 3pm", "Friday 9am"], accepted_slot=None))
    _sync(client, mailer, llm)
    t = client.get(f"/api/threads/{tid}").json()
    assert t["status"] == "interested" and t["label"]["evidence"] == ["Could we talk Thursday at 3pm?"]
    assert t["label"]["details"]["proposed_times"] == ["Thursday at 3pm"]
    assert all(f["status"] == "cancelled" for f in t["follow_ups"])


def test_low_confidence_reply_goes_to_a_person(client, ready, mailer):  # noqa: F811
    cid, did, tid = _sent(client, ready, mailer)
    mailer.reply("t1", "Hmm, maybe. Who else uses this?")
    llm = FakeReplyLLM(ReplyOut(label="interested", confidence=0.4, rationale="Ambiguous",
                                evidence_quotes=["maybe"], return_date=None, referral_name=None, referral_email=None,
                                proposed_times=[], accepted_slot=None))
    _sync(client, mailer, llm)
    t = client.get(f"/api/threads/{tid}").json()
    assert t["status"] == "needs_attention" and t["label"]["needs_review"]
    # a person relabels it; the label's fixed actions run
    r = client.post(f"/api/threads/{tid}/label", json={"label": "not_interested", "note": "read the reply"})
    assert r.status_code == 200 and r.json()["status"] == "not_interested"
    assert r.json()["label"]["classifier"] == "human"


def test_no_model_means_a_person_reads_it(client, ready, mailer):  # noqa: F811
    cid, did, tid = _sent(client, ready, mailer)
    mailer.reply("t1", "What does it cost?")
    _sync(client, mailer, None)
    t = client.get(f"/api/threads/{tid}").json()
    assert t["status"] == "needs_attention" and t["label"]["label"] == "unclear"


def test_out_of_office_postpones_follow_ups(client, ready, mailer):  # noqa: F811
    cid, did, tid = _sent(client, ready, mailer)
    before = client.get(f"/api/threads/{tid}").json()["follow_ups"]
    back = (datetime.now(UTC) + timedelta(days=20)).strftime("%d %B")
    mailer.reply("t1", f"I am out of office until {back}.", subject="Automatic reply: SOC 2",
                 headers={"auto-submitted": "auto-replied"})
    _sync(client, mailer)
    t = client.get(f"/api/threads/{tid}").json()
    assert t["status"] == "active" and t["label"]["label"] == "out_of_office"
    after = t["follow_ups"]
    assert all(a["status"] == "scheduled" for a in after)
    assert datetime.fromisoformat(after[0]["due_at"]) > datetime.fromisoformat(before[0]["due_at"])
    assert datetime.fromisoformat(after[0]["due_at"]) > datetime.now(UTC) + timedelta(days=19)


def test_bounce_marks_address_invalid(client, ready, mailer):  # noqa: F811
    cid, did, tid = _sent(client, ready, mailer)
    b = MailMessage(id="b1", thread_id="bt", rfc_message_id=None, from_email="mailer-daemon@googlemail.com",
                    from_name="Mail Delivery Subsystem", to="me@sender.test",
                    subject="Delivery Status Notification (Failure)", date=None,
                    body_text="Address not found: rahul@example.com", headers={"x-failed-recipients": "rahul@example.com"})
    mailer.messages["b1"] = b
    mailer.search_results["mailer-daemon"] = ["b1"]
    assert _sync(client, mailer).bounces == 1
    t = client.get(f"/api/threads/{tid}").json()
    assert t["status"] == "bounced"
    db = get_sessionmaker()()
    assert db.scalar(select(Contact).where(Contact.email == "rahul@example.com")).email_status == "invalid"
    db.close()
    assert _sync(client, mailer).bounces == 0  # not processed twice


# ---------------------------------------------------------------- follow-ups
def test_follow_up_drafted_for_approval_then_sent_in_thread(client, ready, mailer):  # noqa: F811
    cid, did, tid = _sent(client, ready, mailer)
    ws = _ws_id(client)
    db = get_sessionmaker()()
    # not due yet: nothing happens
    assert tick(db, ws, FakeDraftLLM(bodies=(FOLLOW,))).drafted == 0
    later = datetime.now(UTC) + timedelta(days=30)
    stats = tick(db, ws, FakeDraftLLM(bodies=(FOLLOW,)), now=later)
    assert stats.drafted == 1 and stats.waiting == 1  # step 2 waits for step 1's approval
    db.close()
    fu = client.get("/api/follow-ups").json()
    step1 = next(i for i in fu["items"] if i["step"] == 1)
    assert step1["status"] == "drafted" and step1["draft_id"]
    d = client.get(f"/api/drafts/{step1['draft_id']}").json()
    v = d["versions"][0]
    assert d["kind"] == "follow_up_1" and d["status"] == "needs_review" and v["subject"].startswith("Re: ")
    assert not v["hard_failures"], v["hard_failures"]
    client.post(f"/api/drafts/{d['id']}/approve", json={"version_id": v["id"]})
    r = client.post(f"/api/drafts/{d['id']}/send")
    assert r.status_code == 200 and r.json()["thread_id"] == tid
    mime, thread_id = mailer.sent[1]
    assert thread_id == "t1" and "In-Reply-To: <" in mime
    assert next(i for i in client.get("/api/follow-ups").json()["items"] if i["step"] == 1)["status"] == "sent"

    # the reply arrives before step 2: it is cancelled and never drafted
    mailer.reply("t1", "Not interested, thanks for checking.")
    _sync(client, mailer, FakeReplyLLM(ReplyOut(
        label="not_interested", confidence=0.95, rationale="Declines", evidence_quotes=["Not interested"],
        return_date=None, referral_name=None, referral_email=None, proposed_times=[], accepted_slot=None)))
    db = get_sessionmaker()()
    assert tick(db, ws, FakeDraftLLM(bodies=(FOLLOW,)), now=later + timedelta(days=30)).drafted == 0
    db.close()
    step2 = next(i for i in client.get("/api/follow-ups").json()["items"] if i["step"] == 2)
    assert step2["status"] == "cancelled"


def test_follow_up_that_repeats_the_first_email_is_flagged(client, ready, mailer):  # noqa: F811
    cid, did, tid = _sent(client, ready, mailer)
    db = get_sessionmaker()()
    tick(db, _ws_id(client), FakeDraftLLM(), now=datetime.now(UTC) + timedelta(days=30))  # resends GOOD
    db.close()
    step1 = next(i for i in client.get("/api/follow-ups").json()["items"] if i["step"] == 1)
    v = client.get(f"/api/drafts/{step1['draft_id']}").json()["versions"][0]
    assert any(f["code"] == "repeats_previous" for f in v["hard_failures"])


def test_cancel_follow_up_and_close_thread(client, ready, mailer):  # noqa: F811
    cid, did, tid = _sent(client, ready, mailer)
    fu = client.get("/api/follow-ups").json()["items"]
    r = client.post(f"/api/follow-ups/{fu[0]['id']}/cancel", json={"reason": "Spoke on LinkedIn"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    r = client.post(f"/api/threads/{tid}/close", json={"reason": "Deal handled by AE"})
    assert r.json()["status"] == "closed" and all(f["status"] == "cancelled" for f in r.json()["follow_ups"])
    db = get_sessionmaker()()
    assert db.scalar(select(EmailThread)).status == "closed"
    assert all(t.cancel_reason for t in db.scalars(select(FollowUpTask)))
    db.close()


# ---------------------------------------------------------------- Google OAuth
def test_google_oauth_connect(client, owner, monkeypatch):
    r = client.put("/api/integrations/google", json={"values": {"client_id": "cid.apps.googleusercontent.com",
                                                                "client_secret": "secret-value"}})
    assert r.status_code == 200 and r.json()["oauth"] and not r.json()["oauth_connected"]
    assert r.json()["oauth_redirect_uri"].endswith("/api/integrations/google/oauth/callback")
    url = client.get("/api/integrations/google/oauth/start").json()["url"]
    qs = parse_qs(urlparse(url).query)
    assert qs["access_type"] == ["offline"] and "gmail.send" in qs["scope"][0] and qs["client_id"][0].startswith("cid")
    state = qs["state"][0]

    # a forged or foreign state is refused
    bad = jwt.encode({"ws": "x", "user": "y", "purpose": "google_oauth", "exp": int(time.time()) + 60},
                     "wrong-key-wrong-key-wrong-key-wrong-key", algorithm="HS256")
    r = client.get(f"/api/integrations/google/oauth/callback?state={bad}&code=c", follow_redirects=False)
    assert r.status_code == 303 and "google=error" in r.headers["location"]

    monkeypatch.setattr("app.integrations.providers.google.exchange_code",
                        lambda cid, sec, code, uri: {"refresh_token": "rt-123", "access_token": "at"})
    monkeypatch.setattr("app.integrations.providers.google.GoogleClient.profile",
                        lambda self: {"emailAddress": "Growth@Sender.test"})
    r = client.get(f"/api/integrations/google/oauth/callback?state={state}&code=abc", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/integrations?google=connected")
    g = next(i for i in client.get("/api/integrations").json() if i["key"] == "google")
    assert g["status"] == "connected" and g["oauth_connected"] and g["config"]["account_email"] == "growth@sender.test"
    assert "rt-123" not in str(g)  # secrets are masked
    # a different OAuth client drops the consent
    client.put("/api/integrations/google", json={"values": {"client_id": "other.apps.googleusercontent.com"}})
    g = next(i for i in client.get("/api/integrations").json() if i["key"] == "google")
    assert not g["oauth_connected"] and "account_email" not in g["config"]
