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
| Brute force / abuse | Login limit per IP + email (uniform error messages). Every other write is limited per session: 120/min, and 20/min for calls that spend money or reach outside (research, drafting, send, sync, provider tests). Counters live in Redis, with a per-process fallback; the API returns 429 with `Retry-After` |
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
* Data subject deletion (`POST /contacts/{id}/erase`, owner/admin, the person's name must be typed to confirm): removes the name, address, profile link and sources from the contact, and from every draft version, message, reply classification, meeting and CRM event about them. It cancels follow-ups, closes threads, and deletes learning examples from their drafts. The suppression entry is kept as `sha256:` of the address, so they are never contacted again and the list no longer names them. The audit entry records that an erasure happened and what it touched, not who the person was.
* Retention defaults in `06-database-schema.md`.

## Secrets & configuration
* `.env` never committed; `.env.example` lists names only.
* Required: `DATABASE_URL`, `APP_SECRET_KEY`, `APP_ENCRYPTION_KEY`. Provider keys are entered per workspace in the Integrations page (encrypted) — environment variables can pre-configure them for single-tenant deployments.
* Logs redact `authorization`, `api_key`, `password`, `token`, `secret` fields.

## Audit
Append-only `audit_logs` for: auth events, membership changes, integration changes (never secret values), campaign intake, every state transition, every approval/rejection/edit, every external action and its result.

## Security review (M7)
Reviewed against the threat model above. What was checked, and what changed:

* **Prompt injection.** Scraped text, reply bodies and reviewer edits reach models only as delimited data. No model call has tools. Every model output goes through a Pydantic schema, and its quotes must appear verbatim in the source. Every external action (send, book, CRM write) is a backend service call gated on database state and a person's approval. Learning rules are written by templates from reviewer-approved text, and only a person can activate one.
* **Secrets.** Provider keys and OAuth refresh tokens are Fernet-encrypted at rest. API responses carry masked hints only, and logs redact key-like fields. The OAuth `state` is a signed 10-minute JWT bound to the admin and workspace. Changing the OAuth client drops the stored consent.
* **Session and CSRF.** httpOnly, SameSite=Lax cookie (Secure in production). Writes need `X-Requested-With: sgos`. There is no CORS; the UI is same-origin through the Next.js proxy.
* **Headers.**
  * API: `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`.
  * Web: a Content-Security-Policy (`default-src 'self'`, `frame-ancestors 'none'`, `object-src 'none'`), `X-Frame-Options`, `nosniff`, `Referrer-Policy` and `Permissions-Policy`.
  * Inline scripts are still allowed because Next.js bootstraps with them; moving to nonces is a follow-up.
* **Rate limits.** Login limits, plus the per-session write limits above.
* **Tenancy.** Every query filters by the member's workspace, and foreign ids return 404. A test checks this for campaigns, companies, drafts, threads, slots, meetings, contacts, erasure and CRM retries, and that lists, learning rules and analytics show nothing from another workspace.
* **Idempotency.** Sends, bookings and CRM events each have a unique key, and the row is committed before the provider call. Interrupted calls are reconciled, never retried blindly.
* **SSRF.** The fetcher blocks private, loopback, link-local and metadata ranges, and re-checks every redirect.
* **Privacy.** Retention job, erasure, hashed suppression for erased people. No sensitive categories are collected.

**Known gaps:**
* The CSP allows `'unsafe-inline'` scripts.
* No password reset yet (it needs a mail transport for the app itself).
* The login limiter is still per process.
* No external penetration test has been done.
