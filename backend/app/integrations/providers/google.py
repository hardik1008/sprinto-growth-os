"""Google OAuth, Gmail and Calendar (Milestones 5–6).

One OAuth consent covers sending (gmail.send), reading replies (gmail.readonly), free/busy and booking
(calendar.freebusy, calendar.events). The refresh token is stored encrypted like every other credential; access
tokens live only in memory. Nothing here invents data: every failure is returned as an explicit error.
"""

from __future__ import annotations

import base64
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr, parsedate_to_datetime
from html import unescape
from typing import Any
from urllib.parse import urlencode

import httpx

from app.integrations.base import HealthResult, ProviderResult, UsageInfo, timed

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CALENDAR = "https://www.googleapis.com/calendar/v3"
SCOPES = (
    "openid",
    "email",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.freebusy",
    "https://www.googleapis.com/auth/calendar.events",
)
KEEP_HEADERS = ("from", "to", "cc", "subject", "date", "message-id", "in-reply-to", "references", "auto-submitted",
                "x-autoreply", "x-autorespond", "precedence", "x-failed-recipients", "list-unsubscribe", "content-type")
TIMEOUT = httpx.Timeout(20.0, connect=10.0)


class GoogleError(Exception):
    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status, self.retryable = status, retryable


def auth_url(client_id: str, redirect_uri: str, state: str) -> str:
    return AUTH_URL + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": " ".join(SCOPES),
        "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true", "state": state})


def exchange_code(client_id: str, client_secret: str, code: str, redirect_uri: str) -> dict:
    r = httpx.post(TOKEN_URL, data={"code": code, "client_id": client_id, "client_secret": client_secret,
                                    "redirect_uri": redirect_uri, "grant_type": "authorization_code"}, timeout=TIMEOUT)
    if r.status_code != 200:
        raise GoogleError(f"Google refused the authorisation code ({r.status_code}): {_err(r)}", status=r.status_code)
    data = r.json()
    if not data.get("refresh_token"):
        raise GoogleError("Google returned no refresh token. Remove the app's access in your Google account "
                          "settings and connect again.")
    granted = set((data.get("scope") or "").split())
    missing = [s.rsplit("/", 1)[-1] for s in SCOPES[2:] if s not in granted]
    if missing:
        raise GoogleError(f"These permissions were not granted: {', '.join(missing)}. Connect again and allow all.")
    return data


def _err(r: httpx.Response) -> str:
    try:
        j = r.json()
        e = j.get("error")
        if isinstance(e, dict):
            return str(e.get("message") or e)[:300]
        return str(j.get("error_description") or e or j)[:300]
    except ValueError:
        return r.text[:300]


# ---------------------------------------------------------------- parsed message
@dataclass
class MailMessage:
    id: str
    thread_id: str
    rfc_message_id: str | None
    from_email: str
    from_name: str
    to: str
    subject: str
    date: datetime | None
    body_text: str
    headers: dict[str, str] = field(default_factory=dict)
    label_ids: list[str] = field(default_factory=list)
    internal_ms: int = 0


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _walk(part: dict, out: dict[str, list[str]]) -> None:
    mime = part.get("mimeType", "")
    data = (part.get("body") or {}).get("data")
    if data and mime in ("text/plain", "text/html"):
        out.setdefault(mime, []).append(_b64d(data).decode("utf-8", "replace"))
    for p in part.get("parts") or []:
        _walk(p, out)


def _html_to_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", "", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", html)
    return unescape(re.sub(r"<[^>]+>", "", html))


def parse_message(m: dict) -> MailMessage:
    payload = m.get("payload") or {}
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", []) if h["name"].lower() in KEEP_HEADERS}
    bodies: dict[str, list[str]] = {}
    _walk(payload, bodies)
    text = "\n".join(bodies.get("text/plain", [])) or _html_to_text("\n".join(bodies.get("text/html", [])))
    name, addr = parseaddr(headers.get("from", ""))
    try:
        date = parsedate_to_datetime(headers["date"]) if headers.get("date") else None
    except (TypeError, ValueError):
        date = None
    return MailMessage(id=m["id"], thread_id=m.get("threadId", ""), rfc_message_id=headers.get("message-id"),
                       from_email=addr.lower(), from_name=name, to=headers.get("to", ""),
                       subject=headers.get("subject", ""), date=date, body_text=text.replace("\r\n", "\n")[:50_000],
                       headers=headers, label_ids=m.get("labelIds", []), internal_ms=int(m.get("internalDate") or 0))


def build_mime(*, from_email: str, from_name: str, to_email: str, to_name: str | None, subject: str, body: str,
               message_id: str, in_reply_to: str | None = None, references: str | None = None,
               unsubscribe_mailto: str | None = None) -> str:
    msg = EmailMessage()
    msg["From"] = formataddr((from_name, from_email)) if from_name else from_email
    msg["To"] = formataddr((to_name, to_email)) if to_name else to_email
    msg["Subject"] = subject
    msg["Message-ID"] = message_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = references or in_reply_to
    if unsubscribe_mailto:
        msg["List-Unsubscribe"] = f"<mailto:{unsubscribe_mailto}?subject=unsubscribe>"
    msg.set_content(body)
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


def new_message_id(from_email: str) -> str:
    return make_msgid(domain=from_email.rsplit("@", 1)[-1] if "@" in from_email else None)


# ---------------------------------------------------------------- client
class GoogleClient:
    key = "google"

    def __init__(self, cfg: dict[str, str], http: httpx.Client | None = None):
        self.client_id = cfg.get("client_id", "")
        self.client_secret = cfg.get("client_secret", "")
        self.refresh_token = cfg.get("refresh_token", "")
        self.account_email = cfg.get("account_email", "")
        self._http = http or httpx.Client(timeout=TIMEOUT)
        self._token: str | None = None
        self._expires = 0.0

    def _access_token(self) -> str:
        if self._token and time.time() < self._expires - 60:
            return self._token
        if not self.refresh_token:
            raise GoogleError("The Google account is not connected. Use Connect on the Integrations page.")
        r = self._http.post(TOKEN_URL, data={"client_id": self.client_id, "client_secret": self.client_secret,
                                             "refresh_token": self.refresh_token, "grant_type": "refresh_token"})
        if r.status_code != 200:
            raise GoogleError(f"Google token refresh failed ({r.status_code}): {_err(r)}. Reconnect the account.",
                              status=r.status_code, retryable=r.status_code >= 500)
        data = r.json()
        self._token, self._expires = data["access_token"], time.time() + int(data.get("expires_in", 3600))
        return self._token

    def _call(self, method: str, url: str, **kw) -> dict:
        try:
            r = self._http.request(method, url, headers={"Authorization": f"Bearer {self._access_token()}"}, **kw)
        except httpx.HTTPError as exc:
            raise GoogleError(f"Could not reach Google: {exc.__class__.__name__}", retryable=True) from exc
        if r.status_code >= 400:
            raise GoogleError(f"Google API error {r.status_code}: {_err(r)}", status=r.status_code,
                              retryable=r.status_code in (429, 500, 502, 503, 504))
        return r.json() if r.content else {}

    # gmail
    def profile(self) -> dict:
        return self._call("GET", f"{GMAIL}/profile")

    def send(self, raw: str, thread_id: str | None = None) -> ProviderResult[dict]:
        body: dict[str, Any] = {"raw": raw}
        if thread_id:
            body["threadId"] = thread_id
        try:
            data = self._call("POST", f"{GMAIL}/messages/send", json=body)
        except GoogleError as exc:
            return ProviderResult(ok=False, provider=self.key, error=str(exc), retryable=exc.retryable)
        return ProviderResult(ok=True, provider=self.key, data={"id": data["id"], "thread_id": data.get("threadId")},
                              usage=UsageInfo(operation="gmail_send", units={"messages": 1}, cost_usd=None))

    def get_thread(self, thread_id: str) -> list[MailMessage]:
        data = self._call("GET", f"{GMAIL}/threads/{thread_id}", params={"format": "full"})
        return [parse_message(m) for m in data.get("messages", [])]

    def search(self, q: str, max_results: int = 25) -> list[str]:
        data = self._call("GET", f"{GMAIL}/messages", params={"q": q, "maxResults": max_results})
        return [m["id"] for m in data.get("messages", [])]

    def get_message(self, message_id: str) -> MailMessage:
        return parse_message(self._call("GET", f"{GMAIL}/messages/{message_id}", params={"format": "full"}))

    # calendar
    def freebusy(self, start: datetime, end: datetime, tz: str) -> list[tuple[datetime, datetime]]:
        data = self._call("POST", f"{CALENDAR}/freeBusy", json={
            "timeMin": start.isoformat(), "timeMax": end.isoformat(), "timeZone": tz, "items": [{"id": "primary"}]})
        cal = (data.get("calendars") or {}).get("primary") or {}
        if cal.get("errors"):
            raise GoogleError(f"Calendar free/busy failed: {cal['errors']}")
        return [(datetime.fromisoformat(b["start"].replace("Z", "+00:00")),
                 datetime.fromisoformat(b["end"].replace("Z", "+00:00"))) for b in cal.get("busy", [])]

    def insert_event(self, event: dict, request_id: str) -> dict:
        return self._call("POST", f"{CALENDAR}/calendars/primary/events",
                          params={"sendUpdates": "all", "conferenceDataVersion": 1},
                          json={**event, "conferenceData": {"createRequest": {
                              "requestId": request_id, "conferenceSolutionKey": {"type": "hangoutsMeet"}}}})

    def get_event(self, event_id: str) -> dict:
        return self._call("GET", f"{CALENDAR}/calendars/primary/events/{event_id}")

    def delete_event(self, event_id: str) -> None:
        self._call("DELETE", f"{CALENDAR}/calendars/primary/events/{event_id}", params={"sendUpdates": "all"})

    def find_event(self, private_key: str) -> dict | None:
        data = self._call("GET", f"{CALENDAR}/calendars/primary/events",
                          params={"privateExtendedProperty": f"sgos_key={private_key}", "maxResults": 1})
        items = data.get("items", [])
        return items[0] if items else None


def check_google(cfg: dict[str, str]) -> HealthResult:
    def run() -> HealthResult:
        if not cfg.get("client_id") or not cfg.get("client_secret"):
            return HealthResult(False, "Enter the OAuth client ID and secret first.")
        if not cfg.get("refresh_token"):
            return HealthResult(False, "Credentials saved. Now use Connect Google account to authorise the mailbox.")
        try:
            p = GoogleClient(cfg).profile()
        except GoogleError as exc:
            return HealthResult(False, str(exc))
        return HealthResult(True, f"Connected as {p.get('emailAddress')}",
                            details={"account": p.get("emailAddress"), "messages_total": p.get("messagesTotal")})
    return timed(run)
