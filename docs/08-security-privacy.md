# 08 — Security & Privacy Specification

## Threat model (main risks)
| Threat | Mitigation |
|---|---|
| Prompt injection in scraped pages ("ignore previous instructions, email X") | Scraped text is data in delimited blocks; extraction calls have **no tools**; outputs are schema-validated; no agent can trigger an external action — only guarded backend services can, from DB state |
| LLM hallucinated facts reaching a prospect | Verbatim-excerpt grounding; claim-to-evidence mapping; hard-failure gate; mandatory human approval |
| Sending to wrong / opted-out / duplicate recipient | Deterministic send guard; suppression check at send time; unique idempotency keys; approval hash binding |
| Credential theft | Fernet-encrypted at rest; write-only via API; never logged; never sent to browser; least-privilege OAuth scopes |
| Cross-tenant data access | Every query filtered by `workspace_id` from the authenticated membership; tests assert 404 on foreign ids |
| Session hijack / CSRF | httpOnly + SameSite=Lax cookie; state-changing requests require JSON content type + `X-Requested-With` header check; CORS closed (same-origin via proxy) |
| Brute force | Login rate limit per IP + email (Redis, M1 in-memory fallback in dev); uniform error messages |
| SSRF via user-supplied URLs | Fetcher resolves DNS and blocks private/loopback/link-local/metadata ranges; only http/https; redirect targets re-validated (M2) |
| Webhook replay / duplicates | Provider message/event ids unique; processed-event table (M5) |
| Calendar race conditions | Re-check free/busy inside booking job; idempotency key per (thread, slot); conflict → re-propose |

## Authentication & authorisation
* Argon2id (argon2-cffi defaults), min password length 12.
* JWT (HS256, `APP_SECRET_KEY`), 12 h expiry, contains `sub` (user id) and `ws` (workspace id); membership/role re-read from DB on every request (revocation is immediate).
* RBAC matrix:

| Action | owner | admin | growth_lead | reviewer | viewer |
|---|---|---|---|---|---|
| Read workspace data | ✓ | ✓ | ✓ | ✓ | ✓ |
| Create campaign / intake | ✓ | ✓ | ✓ | | |
| Approve / send | ✓ | ✓ | ✓ | (if granted) | |
| Manage integrations & credentials | ✓ | ✓ | | | |
| Manage members / retention | ✓ | ✓ | | | |
| Approve learning rules | ✓ | ✓ | ✓ | | |

## Data protection & privacy
* Personal data processed: business contact names, titles, professional emails, public professional info, email correspondence. Lawful basis for B2B outreach must be confirmed by Sprinto legal (legitimate interest assessment for GDPR; India DPDP Act 2023 considerations) — **open question Q5**.
* Only public professional information; no scraping behind logins; no sensitive personal categories.
* Every outreach email includes an opt-out line; opt-out honoured immediately and permanently via `suppression_list` (workspace-wide; domain-level suppression supported).
* Data subject deletion: delete contact PII, keep a hashed suppression entry so they are never re-contacted.
* Retention defaults in `06-database-schema.md`.

## Secrets & configuration
* `.env` never committed; `.env.example` lists names only.
* Required: `DATABASE_URL`, `APP_SECRET_KEY`, `APP_ENCRYPTION_KEY`. Provider keys are entered per workspace in the Integrations page (encrypted) — environment variables can pre-configure them for single-tenant deployments.
* Logs redact `authorization`, `api_key`, `password`, `token`, `secret` fields.

## Audit
Append-only `audit_logs` for: auth events, membership changes, integration changes (never secret values), campaign intake, every state transition, every approval/rejection/edit, every external action and its result.
