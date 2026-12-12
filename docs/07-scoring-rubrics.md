# 07 — Scoring Rubric Specification

General rules
1. **The LLM selects anchors; code computes scores.** For each criterion the model returns `{anchor_id, evidence_ids[], rationale}`; the server checks that every cited evidence id exists, belongs to the company, and that its reliability supports the anchor (see "minimum reliability"). Score = anchor points × evidence factor.
2. **Evidence factor** = max reliability among cited evidence that is *verbatim-verified*, capped at 1.0. Inferences (≤ 0.25) can contribute at most 25% of a criterion's points.
3. **Unknown ≠ zero.** A criterion with no qualifying evidence is `unknown`. Totals are reported as `score / known_max` *and* as `score / 100`, plus `coverage = known_max / 100`. Decisions use the rules below, which treat low coverage as "needs review" or "insufficient evidence" rather than as a low score.
4. **Freshness:** evidence older than the criterion's freshness window is down-weighted ×0.5 (stale) and flagged.
5. Weights are engineering heuristics; they will be calibrated against the golden set (M7) before any accuracy is claimed.

## 1. ICP Qualification (100)

| Criterion | Max | Anchors (points) | Min. reliability | Freshness |
|---|---|---|---|---|
| B2B SaaS business model | 20 | Clear B2B SaaS sold to businesses (20) · B2B software with services/hybrid (12) · B2B but not software / B2C SaaS with business tier (5) · Consumer / non-software (0) | 0.75 | 365 d |
| Growth-stage evidence | 15 | Series A–C raised within 36 mo (15) · Seed with strong growth signals or Series D (8) · Bootstrapped with clear scale (8) · Pre-seed / public / large enterprise (2) | 0.85 | 1095 d |
| Compliance urgency | 25 | Publicly pursuing/announcing SOC 2/ISO 27001/GDPR programme or hiring for it now (25) · Sells to regulated/enterprise buyers who demand certification, no certification visible (18) · Has trust page but gaps (e.g. SOC 2 only, expanding to EU) (12) · Mature, multiple certs, in-house GRC team (4) · No relevance (0) | 0.85 | 365 d |
| Enterprise exposure | 15 | Named enterprise, **US** or **government** customers / enterprise plan / SSO-SAML / procurement docs (15) · Mid-market focus with upmarket moves (9) · SMB only (3) | 0.75 | 730 d |
| Organisational scale | 10 | 30–500 employees (10) · 15–29 or 501–1000 (6) · < 15 or > 1000 (2) | 0.75 | 365 d |
| Security hiring | 5 | Open security/GRC/compliance role (5) · Engineering hiring mentioning security duties (3) · None visible (0 — *known* only if careers page was retrieved) | 0.95 | 90 d |
| Industry relevance | 5 | BFSI, Healthcare, Defence, HRTech, DeepTech — per whiteboard (5) · Other B2B SaaS handling customer data (3) · Low data sensitivity (1) | 0.75 | 730 d |
| Growth signals | 5 | Recent launches, new regions, headcount growth, notable partnerships within 12 mo (5) · Some (3) · None (0) | 0.75 | 365 d |

**Hard rejection gates** (→ `not_qualified` regardless of score): not a B2B company (B2B criterion anchor = 0 with reliability ≥ 0.85); company is itself a direct compliance-automation competitor; domain unreachable *and* no third-party evidence the company exists; company is on workspace exclusion/suppression list.

**Manual-review gates** (→ `needs_review` regardless of score): coverage < 60%; any `conflicting` evidence on B2B model, stage or scale; company appears to be an existing Sprinto customer (customer list on sprinto.com or CRM, if connected); acquisition or shutdown signals.

**Decision:** gates first; then ≥ 80 → `qualified`; 65–79 → `needs_review`; < 65 → `not_qualified` **only if coverage ≥ 60%**, otherwise `insufficient_evidence`.

## 2. Buying Intent (100) — independent from ICP

| Signal | Max | Full-score example | Freshness window |
|---|---|---|---|
| Explicit compliance requirement | 30 | Public statement "pursuing SOC 2 Type II", RFP/security questionnaire language, customer-required cert mention | 180 d |
| Audit preparation | 25 | **Existing certificate/report expiring within 6 months** (e.g. ISO 27001 "valid until" on trust page); hiring auditors/consultants; "SOC 2 in progress" on trust page | 180 d |
| Security/compliance hiring | 15 | Open GRC/Security/Compliance role | 90 d |
| Enterprise customer activity | 15 | News of a (potential) enterprise client, new enterprise logos, enterprise tier, SSO/SCIM launch | 365 d |
| International expansion | 10 | US clients, EU/UK/US entity, office or GTM hire (GDPR / regional demands) | 365 d |
| Funding / growth trigger | 5 | Funding round within 12 mo, or public signs of an active raise ("looking to raise") | 365 d |

Bands: ≥ 60 **high**, 35–59 **medium**, < 35 **low**, coverage < 40% **unknown**. Each signal stored in `buying_signals` with evidence and freshness. Intent never changes the ICP decision; it orders the review queue and informs the email angle.

## 3. Decision-maker Score (100)

| Criterion | Max | Anchors |
|---|---|---|
| Problem ownership | 35 | Owns security/compliance (CISO, Head of Security/GRC/Compliance) 35 · CTO/VP Eng with security remit 28 · Founder/CEO at < 100 people 25 · Adjacent (IT, DevOps lead) 15 · Unrelated 0 |
| Decision authority | 25 | Budget owner/C-level 25 · VP/Head 18 · Director 12 · Manager 6 |
| Seniority | 15 | C-level/Founder 15 · VP 12 · Head/Director 9 · Manager 5 · IC 1 |
| Company stage relevance | 10 | Role fits company size (e.g. founder at 30 people, CISO at 400) 10 · partial 5 · poor 0 |
| Current employment | 10 | Source ≤ 180 d on official site 10 · ≤ 365 d 6 · older/unclear 2 · evidence of departure 0 (hard reject) |
| Identity confidence | 5 | Name + title on official page 5 · single third-party source 3 · inferred 0 (cannot be primary) |

Primary = highest ≥ 60 with identity ≥ 3 and employment > 0. Ties → higher problem ownership. None ≥ 50 → "contact not found".

## 4. Email Quality (100) + hard failures

| Dimension | Max | Scoring method |
|---|---|---|
| Factual accuracy | 25 | Each claim maps to evidence id or approved product claim; deterministic: 25 × (grounded claims / total claims); any ungrounded *specific* claim → hard failure |
| Personalisation | 20 | LLM judge with anchors: specific, evidence-backed, relevant to the recipient's role (20) → generic (0) |
| Problem relevance | 15 | Connects a documented situation (trigger) to a compliance pain |
| Sprinto positioning | 15 | Uses only approved positioning statements; one clear value point |
| Opening | 10 | First sentence about them, not us; no clichés ("Hope this finds you well") |
| Conciseness | 5 | Deterministic: body 50–120 words → 5; 121–150 → 3; else 0 |
| CTA | 5 | Single, low-friction ask for a 30-min call; ≤ 20 words |
| Brand voice | 5 | Plain, confident, no hype words list, no exclamation marks |

**Hard failures (override score, block approval button until resolved or explicitly overridden with reason):** unsupported factual claim; wrong person (name ≠ contact); wrong recipient (address ≠ contact's verified email); false product claim (not in the approved claims library); fake personalisation (implies a meeting, conversation, or reading private material); unsupported compliance assumption (e.g. "since you're failing your SOC 2 audit").

**Approved product claims library:** maintained in Settings by an admin; seeded empty — the Growth Lead must enter Sprinto's approved statements (we do not invent Sprinto marketing claims). Drafting is blocked with a clear message until at least one claim exists.

**Uniqueness check** (case: "could not have been sent to anyone else on the list"): see `11-case-reconciliation.md` §3.4.

Target ≥ 90. LLM-judged dimensions use a separate evaluation call with the rubric and the evidence, and record the model and prompt version.

## 5. Evidence Reliability

| Source category | Weight |
|---|---|
| Official company page | 1.00 |
| Official announcement (company newsroom/blog/press release on own domain) | 1.00 |
| Official careers page (own domain or the ATS page linked from it) | 0.95 |
| Regulatory or funding filing | 0.95 |
| Reputable independent publication (allow-list, editable) | 0.85 |
| Third-party company database | 0.75 |
| Unverified search snippet | 0.30 |
| Indirect inference | 0.25 |
| Unsupported statement | 0.00 |

`confidence = reliability × freshness_factor × verbatim_factor` where freshness_factor ∈ {1.0 fresh, 0.5 stale}, verbatim_factor ∈ {1.0 verified excerpt, 0.25 not found}. Only items with `confidence ≥ 0.5` count as *facts* in the dossier; others are listed under "Inferences & weak signals".
