import secrets as secrets_mod
import time
from datetime import UTC, datetime
from urllib.parse import urlencode

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, Admin, Member, request_context
from app.core.config import get_settings
from app.core.crypto import (
    CredentialDecryptionError,
    decrypt_secrets,
    encrypt_secrets,
    mask_secret,
)
from app.integrations.providers import google
from app.integrations.registry import PROVIDERS, get_provider
from app.models import Integration, IntegrationStatus, UsageRecord
from app.services.audit import RequestContext, record_audit

router = APIRouter(prefix="/integrations", tags=["integrations"])


class ConfigureIn(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)


def _describe(key: str, row: Integration | None) -> dict:
    d = PROVIDERS[key]
    return {
        "key": d.key,
        "name": d.name,
        "capabilities": [c.value for c in d.capabilities],
        "description": d.description,
        "docs_url": d.docs_url,
        "cost_note": d.cost_note,
        "licence": d.licence,
        "health_check_note": d.health_check_note,
        "available": d.health_check is not None,
        "available_from_milestone": d.available_from_milestone,
        "fields": [
            {"key": f.key, "label": f.label, "secret": f.secret, "required": f.required, "placeholder": f.placeholder,
             "help": f.help}
            for f in d.fields
        ],
        "status": row.status if row else IntegrationStatus.not_configured,
        "config": row.config if row else {},
        "secret_hints": row.secret_hints if row else {},
        "last_checked_at": row.last_checked_at if row else None,
        "last_error": row.last_error if row else None,
        "oauth": d.oauth,
        "oauth_connected": bool(row and d.oauth and "refresh_token" in (row.secret_hints or {})),
        "oauth_redirect_uri": oauth_redirect_uri() if d.oauth else None,
    }


def _row(db, workspace_id, key: str) -> Integration | None:
    return db.scalar(select(Integration).where(Integration.workspace_id == workspace_id, Integration.provider == key))


def _require_available(key: str):
    d = get_provider(key)
    if not d:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown provider")
    if d.health_check is None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"{d.name} is not available yet (planned for milestone {d.available_from_milestone}).")
    return d


@router.get("")
def list_integrations(member: Member, db: DB) -> list[dict]:
    rows = {r.provider: r for r in db.scalars(select(Integration).where(Integration.workspace_id == member.workspace_id))}
    return [_describe(k, rows.get(k)) for k in PROVIDERS]


@router.put("/{key}")
def configure(key: str, body: ConfigureIn, member: Admin, db: DB, ctx: RequestContext = Depends(request_context)) -> dict:
    d = _require_available(key)
    row = _row(db, member.workspace_id, key)
    try:
        existing_secrets = decrypt_secrets(row.secrets_encrypted) if row else {}
    except CredentialDecryptionError:
        existing_secrets = {}  # unreadable secrets must be re-entered; required-field check below enforces it

    config, secrets = dict(row.config) if row else {}, dict(existing_secrets)
    if d.oauth and ((body.values.get("client_id") or "").strip() not in ("", config.get("client_id"))
                    or (body.values.get("client_secret") or "").strip()):
        # A different OAuth client invalidates the consent: the account must be connected again.
        secrets.pop("refresh_token", None)
        config.pop("account_email", None)
    for f in d.fields:
        val = (body.values.get(f.key) or "").strip()
        if val:
            (secrets if f.secret else config)[f.key] = val
        elif not f.secret and f.key in body.values:
            config.pop(f.key, None)  # explicit clear of a non-secret field
    missing = [f.label for f in d.fields if f.required and not (secrets.get(f.key) or config.get(f.key))]
    if missing:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Missing required fields: {', '.join(missing)}")

    if row is None:
        row = Integration(workspace_id=member.workspace_id, provider=key, capability=d.capabilities[0].value,
                          status=IntegrationStatus.configured, priority=d.default_priority)
        db.add(row)
    row.config = config
    row.secrets_encrypted = encrypt_secrets(secrets) if secrets else None
    row.secret_hints = {k: mask_secret(v) for k, v in secrets.items()}
    row.status = IntegrationStatus.configured
    row.last_error = None
    db.flush()
    # Audit records which fields changed — never secret values.
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="integration.configured",
                 entity_type="integration", entity_id=row.id,
                 after={"provider": key, "fields_set": sorted(k for k, v in body.values.items() if v)}, ctx=ctx)
    db.commit()
    return _describe(key, row)


# ---------------------------------------------------------------- Google OAuth (M5)
STATE_TTL = 600


def oauth_redirect_uri() -> str:
    return get_settings().app_public_url.rstrip("/") + "/api/integrations/google/oauth/callback"


def _back(result: str, message: str | None = None) -> RedirectResponse:
    q = urlencode({"google": result, **({"message": message[:300]} if message else {})})
    return RedirectResponse(f"{get_settings().app_public_url.rstrip('/')}/integrations?{q}", status_code=303)


@router.get("/google/oauth/start")
def google_oauth_start(member: Admin, db: DB) -> dict:
    row = _row(db, member.workspace_id, "google")
    if row is None or not row.config.get("client_id"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Save the OAuth client ID and secret first.")
    state = jwt.encode({"ws": str(member.workspace_id), "user": str(member.user_id), "purpose": "google_oauth",
                        "nonce": secrets_mod.token_urlsafe(12), "exp": int(time.time()) + STATE_TTL},
                       get_settings().secret_key, algorithm="HS256")
    return {"url": google.auth_url(row.config["client_id"], oauth_redirect_uri(), state)}


@router.get("/google/oauth/callback", include_in_schema=False)
def google_oauth_callback(member: Admin, db: DB, ctx: RequestContext = Depends(request_context),
                          state: str = "", code: str = "", error: str = "") -> RedirectResponse:
    try:
        claims = jwt.decode(state, get_settings().secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return _back("error", "The sign-in link expired or was tampered with. Start again.")
    # The consent must come back to the same signed-in admin and workspace that started it.
    if (claims.get("purpose") != "google_oauth" or claims.get("ws") != str(member.workspace_id)
            or claims.get("user") != str(member.user_id)):
        return _back("error", "This consent was started by a different user or workspace.")
    if error or not code:
        return _back("error", f"Google did not grant access: {error or 'no code returned'}.")
    row = _row(db, member.workspace_id, "google")
    if row is None:
        return _back("error", "Save the OAuth client first.")
    try:
        stored = decrypt_secrets(row.secrets_encrypted)
        tokens = google.exchange_code(row.config["client_id"], stored.get("client_secret", ""), code,
                                      oauth_redirect_uri())
        stored["refresh_token"] = tokens["refresh_token"]
        profile = google.GoogleClient({**row.config, **stored}).profile()
    except (CredentialDecryptionError, google.GoogleError) as exc:
        row.status, row.last_error = IntegrationStatus.error, str(exc)
        db.commit()
        return _back("error", str(exc))
    row.secrets_encrypted = encrypt_secrets(stored)
    row.secret_hints = {k: mask_secret(v) for k, v in stored.items()}
    row.config = {**row.config, "account_email": profile.get("emailAddress", "").lower()}
    row.status, row.last_error, row.last_checked_at = IntegrationStatus.connected, None, datetime.now(UTC)
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="integration.oauth_connected",
                 entity_type="integration", entity_id=row.id,
                 after={"provider": "google", "account": row.config["account_email"]}, ctx=ctx)
    db.commit()
    return _back("connected")


@router.post("/{key}/test")
def test_connection(key: str, member: Admin, db: DB, ctx: RequestContext = Depends(request_context)) -> dict:
    d = _require_available(key)
    row = _row(db, member.workspace_id, key)
    if not row:
        raise HTTPException(status.HTTP_409_CONFLICT, "Configure this provider before testing it")
    try:
        cfg = {**row.config, **decrypt_secrets(row.secrets_encrypted)}
        result = d.health_check(cfg)  # real network call
    except CredentialDecryptionError as exc:
        result = None
        message, ok = str(exc), False
    if result is not None:
        message, ok = result.message, result.ok

    row.status = IntegrationStatus.connected if ok else IntegrationStatus.error
    row.last_checked_at = datetime.now(UTC)
    row.last_error = None if ok else message
    if result is not None:
        u = result.usage
        db.add(UsageRecord(
            workspace_id=member.workspace_id, provider=key, operation=u.operation if u else "health_check",
            units=u.units if u else {"requests": 1}, cost_usd=u.cost_usd if u else None,
            cost_is_estimate=u.cost_is_estimate if u else True, status="ok" if ok else "error",
            latency_ms=result.latency_ms,
        ))
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="integration.tested",
                 entity_type="integration", entity_id=row.id, after={"provider": key, "ok": ok, "message": message},
                 ctx=ctx)
    db.commit()
    return {"ok": ok, "message": message, "details": result.details if result else {},
            "latency_ms": result.latency_ms if result else None, "integration": _describe(key, row)}


@router.delete("/{key}", status_code=status.HTTP_204_NO_CONTENT)
def remove(key: str, member: Admin, db: DB, ctx: RequestContext = Depends(request_context)) -> None:
    if not get_provider(key):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown provider")
    row = _row(db, member.workspace_id, key)
    if not row:
        return
    record_audit(db, workspace_id=member.workspace_id, actor_user_id=member.user_id, action="integration.removed",
                 entity_type="integration", entity_id=row.id, before={"provider": key}, ctx=ctx)
    db.delete(row)
    db.commit()
