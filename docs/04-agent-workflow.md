# 04 — Agent Workflow Specification

Each agent has: **inputs**, **outputs (persisted)**, **tools**, **deterministic checks**, **failure states**, **milestone**. LLM steps always return Pydantic-validated structured output; any validation failure is a recorded error, never coerced into a "best guess".

## State machine (per company in a campaign)

```
pending ─► researching ─► research_failed
              │
              ▼
          qualifying ─► disqualified | needs_review | insufficient_evidence
              │ (qualified or human-cleared)
              ▼
       discovering_contacts ─► contact_not_found
              │
              ▼
        verifying_email ─► email_unverifiable (blocked from send)
              │
              ▼
           drafting ─► draft_failed_quality (hard failure, needs regenerate/edit)
              │
              ▼
        awaiting_review ─► rejected
              │ approve (hash-bound)
              ▼
          approved ─► sending ─► sent ─► replied ─► meeting_booked
                                  │        └─► closed_not_interested / opted_out
                                  └─► follow_up_scheduled ─► follow_up_sent …
```

Transitions are validated in code (`ALLOWED_TRANSITIONS` map). Every transition writes an `audit_logs` row.

---

### Agent 1 — Campaign Intake (M1)
* **Input:** pasted text (URLs separated by newlines/commas/whitespace) or CSV/XLSX (first column that looks like URLs/domains, or a column named `website`/`url`/`domain`).
* **Processing:** strip, lowercase, add scheme if missing, parse; reject non-http(s) schemes, IPs, `localhost`, single-label hosts, hosts with no public suffix (PSL), common non-company hosts (linkedin.com, crunchbase.com, etc. — flagged "not a company website"); registrable domain = eTLD+1; dedupe within upload and against existing workspace companies (re-linked, not duplicated).
* **Output:** `campaigns`, `companies` (unique `(workspace_id, domain)`), `campaign_companies` (unique `(campaign_id, company_id)`), intake report (accepted / duplicates / invalid with reasons) stored on campaign as `intake_report` JSON. Source metadata: filename, sheet, row number, raw value, uploader, timestamp.
* **Failure states:** empty input; file too large (> 2 MB) or > 500 rows; unparsable file → explicit error.

### Agent 2 — Company Research (M2)
* **Tools:** WebExtractor (official site), WebSearchProvider (news/funding/compliance mentions).
* **Page discovery:** homepage links + sitemap.xml + well-known paths (`/security`, `/trust`, `/careers`, `/about`, `/team`, `/leadership`, `/customers`, `/news`, `/press`, `/blog`), limited to the company's registrable domain and known trust-centre hosts (e.g. `trust.<domain>`, `<company>.trust.page` only if linked from the official site).
* **Budget:** ≤ 25 pages/company, ≤ 8 search queries; robots.txt respected; per-host politeness delay.
* **Output:** `research_documents` (url, title, fetched_at, published_at if detectable, content hash, text, fetch method, http status) — raw HTML is not stored.

### Agent 3 — Evidence Validation (M2)
* LLM extracts `{claim, excerpt, claim_type: fact|inference, criterion_tags[]}` per document.
* **Deterministic checks:** excerpt must appear verbatim (whitespace/quote-normalised) in the document text, else downgraded to `inference` (reliability ≤ 0.25); source category from URL/host rules (official domain, careers, press release, third-party); freshness from published/retrieved dates; near-duplicate detection (content hash + shingled Jaccard ≥ 0.9); contradiction detection between claims on the same attribute (e.g. two different headcount ranges) → both flagged `conflicting`.
* **Prompt-injection defence:** documents are passed in delimited `<untrusted_document>` blocks with an instruction that their contents are data; outputs are schema-only; no tool access during extraction.

### Agent 4 — ICP Qualification (M2) — rubric in `07-scoring-rubrics.md`
### Agent 5 — Buying Intent (M3) — rubric in `07-scoring-rubrics.md`

### Agent 6 — Decision-Maker Discovery (M3)
* Candidates only from documents in the evidence store (leadership pages, press releases, careers posts naming a hiring manager) or an enrichment provider response. **A person without a source document is never created.**
* Scored with the contact rubric; primary + up to 3 alternatives; "contact not found" if no candidate ≥ 50.

### Agent 7 — Email Discovery & Verification (M3)
* Finder chain per ADR-0009. Pattern inference only from ≥ 2 observed addresses at the domain.
* Status taxonomy: `verified`, `risky`, `catch_all`, `unknown`, `invalid`, `suppressed`. Suppression check overrides everything.
* Send eligibility: only `verified` (and `risky`/`catch_all` with explicit per-contact human override recorded in audit). `unknown`/`invalid`/`suppressed` are never sendable.

### Agent 8 — Personalisation (M4)
* Builds a **personalisation brief**: list of allowed hooks, each with evidence id(s). Drafting may only use hooks in the brief.

### Agent 9 — Email Drafting (M4)
* Inputs: brief, active learning rules (versioned; recorded per draft version as `learning_rule_ids`), Sprinto positioning library (approved product claims only — see `07` §4).
* Output: subject + body + `claims[]` each mapped to evidence ids or to an approved product claim id.
* Quality evaluation: rubric (100 pts) + hard-failure checks; target ≥ 90; up to 2 automatic regeneration attempts, then hand to human with failures shown.

### Agent 10 — Human Review (M4)
* Approve / edit-and-approve / reject (reason required) / regenerate (with optional instruction) / change recipient (re-runs verification + quality checks).
* `approvals.content_hash = sha256(canonical_json({to, from_account_id, subject, body_text}))`. Any edit creates a new `draft_versions` row; approvals referencing older versions become invalid automatically (checked at send time, and the UI shows "approval invalidated by edit").

### Agent 11 — Email Execution (M5)
* Guard checks (all from DB inside a `SELECT … FOR UPDATE` transaction): approval valid & hash matches current version; recipient status sendable; not suppressed; no existing `email_messages` row with the same idempotency key (`sha256(draft_version_id)`), unique constraint enforced; mailbox connected and token valid; campaign/day limits not exceeded.
* Records Gmail message id, thread id, sent_at.

### Agent 12 — Reply Intelligence (M5)
* Classes: interested, interested_with_question, not_interested_hard, not_interested_soft (→ one approved case-study follow-up, see doc 11 §3.2), referral, out_of_office, unsubscribe, bounce, wrong_product, ambiguous.
* Deterministic pre-classifiers first: bounce (DSN headers / mailer-daemon), auto-reply (`Auto-Submitted`, `X-Autoreply`), explicit unsubscribe phrases → immediate suppression **before** any LLM call.
* LLM classification with calibrated confidence; action rules: unsubscribe/bounce act immediately; not_interested stops cadence; interested → propose slots (human confirms initially); ambiguous or confidence < 0.7 → human queue.

### Agent 13 — Follow-up (M5)
* Default cadence: +3 business days (whiteboard), then +7 business days (Asia/Kolkata calendar, configurable). Stop conditions checked **immediately before send** by re-reading the Gmail thread. Follow-ups require human approval initially (same hash-binding).

### Agent 14 — Meeting Scheduling (M6)
* Free/busy from Google Calendar; slots 30 min, Mon–Fri 10:00–18:00 IST; configurable buffer (default 15 min) both sides so no back-to-back; propose 3 slots across ≥ 2 days.
* Parse prospect's proposed times (LLM → structured datetime + tz) → validate against rules → re-check free/busy → create event with idempotency key `sha256(thread_id + slot_start)` → confirm. Race: if slot taken between check and create, re-propose.

### Agent 15 — CRM (M6)
* `crm_outbox` rows are written in the same transaction as the event (sent, reply, opt-out, bounce, meeting). A worker delivers them every 2 minutes, in order per company, with backoff (2^attempts min, 5 tries). With no CRM connected, events stay pending and visible on the Integrations page.

### Agent 16 — Learning (M7)
* On approval of a draft a person edited, the agent's last version is compared with the approved one, with no model involved. It checks length (≤ 80% or ≥ 125% of the words), the subject line (first emails), the opening sentence, the closing ask, and 3-word phrases the reviewer deleted.
* A **proposed rule** needs the same signal in ≥ 3 approved drafts for ≥ 3 different companies. A deleted phrase is grown to the longest wording common to those drafts. Its wording comes from a template filled with the real examples.
* A person activates a rule, and may reword it first. Only active rules (at most 12) go into the drafting and follow-up prompts, and each draft version records which ones it used.
* Revise creates a new version. Retire switches a rule off. Activating an older version is a rollback. A rejected rule returns only with 3 new supporting drafts.
* No fine-tuning.
