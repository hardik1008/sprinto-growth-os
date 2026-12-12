"""Resolve a workspace's configured providers into ready-to-use adapters."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import CredentialDecryptionError, decrypt_secrets
from app.integrations.providers.llm import LLM_ADAPTERS
from app.integrations.providers.search import SEARCH_ADAPTERS
from app.models import Integration, IntegrationStatus

USABLE = (IntegrationStatus.connected, IntegrationStatus.configured)


def _candidates(db: Session, workspace_id: uuid.UUID, keys) -> list[Integration]:
    return list(db.scalars(
        select(Integration)
        .where(Integration.workspace_id == workspace_id, Integration.provider.in_(list(keys)),
               Integration.status.in_(USABLE))
        .order_by(Integration.priority, Integration.created_at)
    ))


def _build(row: Integration, adapters: dict):
    try:
        cfg = {**row.config, **decrypt_secrets(row.secrets_encrypted)}
    except CredentialDecryptionError:
        return None
    return adapters[row.provider](cfg)


def get_llm(db: Session, workspace_id: uuid.UUID):
    for row in _candidates(db, workspace_id, LLM_ADAPTERS):
        adapter = _build(row, LLM_ADAPTERS)
        if adapter:
            return adapter
    return None


def get_search(db: Session, workspace_id: uuid.UUID):
    for row in _candidates(db, workspace_id, SEARCH_ADAPTERS):
        adapter = _build(row, SEARCH_ADAPTERS)
        if adapter:
            return adapter
    return None


def llm_configured(db: Session, workspace_id: uuid.UUID) -> bool:
    return bool(_candidates(db, workspace_id, LLM_ADAPTERS))


def llm_block_reason(db: Session, workspace_id: uuid.UUID) -> str | None:
    """Why research cannot start for lack of a usable language model, or None if one is usable."""
    if _candidates(db, workspace_id, LLM_ADAPTERS):
        return None
    failing = db.scalars(select(Integration).where(
        Integration.workspace_id == workspace_id, Integration.provider.in_(list(LLM_ADAPTERS)),
        Integration.status == IntegrationStatus.error)).first()
    if failing:
        return (f"The language-model connection ({failing.provider}) failed its last test: "
                f"{(failing.last_error or 'unknown error')[:300]} Fix or replace the key on the Integrations page.")
    return ("No language model is connected. Add an OpenAI-compatible or Anthropic key on the Integrations page first.")


def get_email_finders(db: Session, workspace_id: uuid.UUID) -> list:
    from app.integrations.providers.email import EMAIL_FINDERS

    return [a for a in (_build(r, EMAIL_FINDERS) for r in _candidates(db, workspace_id, EMAIL_FINDERS)) if a]


def get_email_verifier(db: Session, workspace_id: uuid.UUID):
    from app.integrations.providers.email import EMAIL_VERIFIERS

    for row in _candidates(db, workspace_id, EMAIL_VERIFIERS):
        adapter = _build(row, EMAIL_VERIFIERS)
        if adapter:
            return adapter
    return None


def get_google(db: Session, workspace_id: uuid.UUID):
    """The connected Google client, or None. Requires a completed OAuth consent (a stored refresh token)."""
    from app.integrations.providers.google import GoogleClient

    row = db.scalar(select(Integration).where(Integration.workspace_id == workspace_id,
                                              Integration.provider == "google", Integration.status.in_(USABLE)))
    if row is None:
        return None
    try:
        cfg = {**row.config, **decrypt_secrets(row.secrets_encrypted)}
    except CredentialDecryptionError:
        return None
    return GoogleClient(cfg) if cfg.get("refresh_token") else None


def get_crm(db: Session, workspace_id: uuid.UUID):
    from app.integrations.providers.crm import CRM_ADAPTERS

    for row in _candidates(db, workspace_id, CRM_ADAPTERS):
        adapter = _build(row, CRM_ADAPTERS)
        if adapter:
            return adapter
    return None
