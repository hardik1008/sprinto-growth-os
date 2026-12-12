# 10 — API Reference

Base path `/api`. Interactive OpenAPI docs at `/api/docs` when `APP_ENV` ≠ `production`.

Conventions
* Auth: `sgos_session` httpOnly cookie set by `/auth/register` or `/auth/login`.
* Every `POST/PUT/PATCH/DELETE` must send `X-Requested-With: sgos` (CSRF defence) — otherwise `403`.
* Errors: `{"detail": string | object}`. Intake failures return `422` with `{"detail": {"message", "report"}}`.
* All resources are scoped to the caller's workspace; foreign ids return `404`.

| Method | Path | Role | Description |
|---|---|---|---|
| GET | `/health` | public | DB connectivity check |
| GET | `/auth/registration-status` | public | `{open, has_users}` |
| POST | `/auth/register` | public (first user, or when open) | Create user + workspace (owner) |
| POST | `/auth/login` | public | Rate-limited: 10 attempts / 5 min per IP+email |
| POST | `/auth/logout` | any | Clears cookie |
| GET | `/auth/me` | member | Current user, workspace, role |
| GET | `/dashboard` | member | Real counts: companies by status, campaigns, suppressions, integration status, usage this month, recent audit |
| GET | `/campaigns` | member | Campaign list with intake counts |
| POST | `/campaigns/paste` | owner/admin/growth_lead | `{name, websites}` → `{id, report}` |
| POST | `/campaigns/upload` | owner/admin/growth_lead | multipart `name`, `file` (.csv/.xlsx ≤ 2 MB, ≤ 500 rows) |
| GET | `/campaigns/{id}` | member | Campaign, companies with original row values, full intake report |
| PATCH | `/campaigns/{id}` | operator | `{status}` |
| POST | `/campaigns/{id}/research` | operator | `{scope: pending\|all}` → `{queued, already_running, considered}`; `409` with the reason if no usable LLM; `503` if the job queue is down |
| GET | `/companies?q=&status=&limit=&offset=` | member | Company list with latest ICP summary `{score, decision, coverage, version}` |
| GET | `/companies/{id}` | member | Dossier: campaigns, runs, `active_run`, latest `icp_assessment` (criteria, gates, samples, flags, model, prompt version), `intent_assessment` (signals, band, top trigger), its `evidence`, `documents` of the latest finished run, current `contacts`, `active_people_run` |
| POST | `/companies/{id}/research` | operator | Queue research → `202 {run, created}`; an active run is returned instead of starting a second |
| POST | `/companies/{id}/contacts/discover` | operator | Queue decision-maker discovery → `202 {run, created}`; `409` if not researched, disqualified, or no LLM |
| GET | `/contacts?rank=&email_status=` | member | Current contacts across companies with `counts` per rank |
| GET | `/contacts/{id}` | member | Contact with score breakdown, sources, and every finder/verifier call |
| POST | `/contacts/{id}/find-email` | operator | Run the connected finder chain + verifier for this contact; `409` if none connected or contact rejected |
| POST | `/contacts/{id}/make-primary` | operator | `{reason}`; human override, audited; refused for departed or unidentified people |
| GET/POST | `/claims` | member / owner/admin | Approved Sprinto statements (`{kind, title, statement, url}`); none are seeded |
| PUT | `/claims/{id}` | owner/admin | Edit or deactivate a statement |
| GET/PUT | `/workspace/outreach` | member / owner/admin | Sender name/title/company, signature, opt-out line, meeting length, daily send limit, follow-up days; returns `footer_preview` |
| POST | `/companies/{id}/drafts` | operator | Start a first-touch draft for the primary contact → `202 {draft_id, created}`; `409` if no LLM, no sender name, no approved statement, no primary contact, or no usable evidence |
| POST | `/campaigns/{id}/drafts` | operator | Same for every company in the campaign → `{created, existing, skipped: [{domain, reason}]}` |
| GET | `/drafts?status=` | member | Review queue: needs review first, then by intent band; `counts` per status |
| GET | `/drafts/{id}` | member | Draft with brief, every version (quality breakdown, hard failures, claims, hash, approval), recipient gate, approval state, alternative contacts |
| POST | `/drafts/{id}/edit` | operator | `{base_version_id, subject, body_text, note}` → new human version, re-evaluated; `409` if `base_version_id` is stale |
| POST | `/drafts/{id}/approve` | operator | `{version_id, override_reason?}`; binds to the version's sha256; reason (≥ 10 chars) required for hard failures or an unverified address; blocked for invalid/suppressed/missing addresses |
| POST | `/drafts/{id}/revoke` · `/reject` | operator | `{reason}` |
| POST | `/drafts/{id}/regenerate` | operator | `{instruction?}` → `202 {run_id}`; any approval stops counting |
| POST | `/drafts/{id}/recipient` | operator | `{base_version_id, contact_id}` → new version addressed to another current contact of the company |
| POST | `/drafts/{id}/send` | operator | Sends the approved current version from the connected mailbox. Re-checks approval hash, recipient gate, suppression, thread state (follow-ups) and the daily limit. Idempotent per version; `409` with every reason when refused, `502` if Gmail refused (nothing sent) |
| GET | `/mailbox` | member | Connected account, sent today vs daily limit, last sync result, sends with unknown outcome |
| POST | `/mailbox/sync` | operator | Queue a sync now (it also runs every `MAIL_SYNC_SECONDS`) → `202` |
| GET | `/threads?status=` | member | Conversations with latest reply label and next follow-up; `counts` per status |
| GET | `/threads/{id}` | member | Messages (with classifications and their quotes and actions) and follow-up tasks |
| POST | `/threads/{id}/label` | operator | `{label, note}`: a person corrects the latest reply's label and its fixed actions run. Refused for opted-out or bounced threads |
| POST | `/threads/{id}/close` | operator | `{reason}`; cancels pending follow-ups |
| GET | `/follow-ups?status=` | member | Follow-up tasks with due time, state and draft link |
| POST | `/follow-ups/{id}/cancel` | operator | `{reason}`; also rejects a pending follow-up draft |
| GET/PUT | `/workspace/meetings` | member / owner/admin | Meeting rules: timezone, day_start, day_end, buffer_minutes (≥5), min_notice_hours, horizon_days, slots_to_offer |
| GET | `/threads/{id}/slots` | member | Free slots from live free/busy, the rules, the open proposal and the thread's meetings; 409 if no calendar |
| POST | `/threads/{id}/propose-times` | operator | Creates (or returns) the scheduling draft listing offered times; it needs approval before sending |
| POST | `/threads/{id}/meetings` | operator | `{start}` (time-zone aware ISO); re-checks rules and free/busy, then books idempotently; 409 with the reasons if not allowed |
| POST | `/meetings/{id}/cancel` | operator | `{reason}`; deletes the calendar event |
| GET | `/meetings?scope=upcoming|past|all` | member | Meetings, open proposals, `calendar_connected` |
| GET | `/crm/outbox?status=` | member | CRM events with status counts, errors and connection state |
| POST | `/crm/events/{id}/retry` | operator | Failed event back to pending |
| POST | `/crm/flush` | operator | Queue delivery now (202); 409 if no CRM, 503 if the job queue is down |
| GET | `/learning` | member | Stats, every rule version with its evidence and usage count, recent edit examples |
| POST | `/learning/rules/{id}/activate` | operator | Proposed → active (optional `{text}` rewording), or retired → active (rollback); the other active version is retired |
| POST | `/learning/rules/{id}/revise` | operator | `{text}`; new active version, old one retired |
| POST | `/learning/rules/{id}/retire` | operator | `{reason}` |
| POST | `/learning/rules/{id}/reject` | operator | `{reason}`; proposed only |
| POST | `/learning/recompute` | operator | Re-run rule proposal over recorded examples |
| GET | `/analytics?days=7..365` | member | Funnel, rates (null when nothing to divide by), weekly activity, drafting quality, campaigns, provider usage |
| POST | `/contacts/{id}/erase` | owner/admin | `{reason, confirm_name}`; right to erasure (see 08) |
| GET | `/integrations/google/oauth/start` | owner/admin | `{url}` to Google's consent screen; `state` is a signed, 10-minute token bound to the user and workspace |
| GET | `/integrations/google/oauth/callback` | owner/admin (browser) | Exchanges the code, stores the refresh token encrypted, records the account; redirects to `/integrations?google=connected|error` |
| — | all writes | — | Rate-limited per session (429 + `Retry-After`) |
| GET | `/integrations` | member | Provider catalogue + workspace status (secrets masked) |
| PUT | `/integrations/{key}` | owner/admin | `{values: {field: value}}`; empty secret keeps the stored one |
| POST | `/integrations/{key}/test` | owner/admin | Performs a real provider call; records usage; returns `{ok, message, details, latency_ms}` |
| DELETE | `/integrations/{key}` | owner/admin | Remove credentials |
| GET | `/audit?action=&entity_type=&entity_id=&before=&limit=` | member | Keyset-paginated audit log |
| GET | `/runs` | member | Agent runs |
| GET | `/runs/{id}` | member | Run with ordered timeline events |
| GET/PATCH | `/workspace` | member / owner/admin | Name, timezone (IANA validated) |
| GET/POST | `/workspace/members` | member / owner/admin | List / add (temporary password) |
| PATCH | `/workspace/members/{user_id}` | owner/admin | Change role; last owner protected |
| GET/POST | `/workspace/suppressions` | member / operator | `{email}` or `{domain}` |
| DELETE | `/workspace/suppressions/{id}` | owner/admin | Manual entries only — opt-outs/complaints are permanent |

## Intake report shape

```json
{
  "total_rows": 7,
  "accepted":   [{"raw": "...", "row": 1, "domain": "...", "company_id": "...", "existing_in_workspace": false}],
  "duplicates": [{"raw": "...", "row": 2, "domain": "...", "reason": "Duplicate within this upload", "first_row": 1}],
  "invalid":    [{"raw": "...", "row": 4, "sheet": null, "reason": "LinkedIn profile/page, not the company website"}],
  "suppressed": [{"raw": "...", "row": 5, "domain": "...", "reason": "Domain is on the suppression list"}],
  "counts": {"accepted": 2, "new_companies": 2, "already_in_workspace": 0, "duplicates": 1, "invalid": 4, "suppressed": 0}
}
```
