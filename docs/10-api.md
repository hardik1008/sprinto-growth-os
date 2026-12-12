# 10 — API Reference (Milestones 1–2)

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
