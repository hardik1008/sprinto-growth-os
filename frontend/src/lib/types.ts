export type Role = "owner" | "admin" | "growth_lead" | "reviewer" | "viewer";

export interface Session {
  user: { id: string; email: string; full_name: string };
  workspace: { id: string; name: string; timezone: string };
  role: Role;
}

export type CompanyStatus =
  | "pending" | "researching" | "research_failed" | "qualifying" | "qualified" | "needs_review"
  | "disqualified" | "insufficient_evidence" | "discovering_contacts" | "contact_not_found" | "drafting"
  | "awaiting_review" | "approved" | "sent" | "replied" | "meeting_booked" | "closed" | "opted_out";

export interface IntakeCounts {
  accepted: number;
  new_companies: number;
  already_in_workspace: number;
  duplicates: number;
  invalid: number;
  suppressed: number;
}

export interface IntakeReport {
  total_rows: number;
  accepted: { raw: string; row: number | null; domain: string; company_id: string; existing_in_workspace: boolean }[];
  duplicates: { raw: string; row: number | null; domain: string; reason: string; first_row: number | null }[];
  invalid: { raw: string; row: number | null; sheet: string | null; reason: string }[];
  suppressed: { raw: string; row: number | null; domain: string; reason: string }[];
  counts: IntakeCounts;
}

export interface CampaignSummary {
  id: string;
  name: string;
  status: string;
  source: "manual" | "csv" | "xlsx";
  source_filename: string | null;
  created_at: string;
  company_count: number;
  counts: Partial<IntakeCounts>;
}

export type IcpDecision = "qualified" | "needs_review" | "not_qualified" | "insufficient_evidence";

export type IcpFlag = "split_decision" | "near_threshold" | "partial_samples";

export interface IcpSample {
  score: number | null;
  decision: IcpDecision | null;
  coverage?: number;
  error?: boolean;
}

export interface IcpSummary {
  score: number;
  decision: IcpDecision;
  coverage: number;
  version: number;
  created_at: string;
  flags?: IcpFlag[];
}

export interface CompanyRow {
  id: string;
  domain: string;
  website_url: string;
  display_name: string | null;
  status: CompanyStatus;
  created_at: string;
  updated_at: string;
  icp?: IcpSummary | null;
  intent?: { score: number; band: IntentBand; coverage: number } | null;
}

export interface RunRef {
  id: string;
  agent: string;
  status: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
}

export interface Evidence {
  id: string;
  claim: string;
  excerpt: string;
  claim_type: "fact" | "inference";
  source_category: string;
  category_label: string | null;
  reliability: number;
  confidence: number;
  verbatim_verified: boolean;
  published_at: string | null;
  retrieved_at: string;
  freshness_days: number | null;
  criterion_tags: string[];
  is_fact: boolean;
  source_url: string | null;
  source_title: string | null;
  document_id: string;
}

export interface ResearchDocument {
  id: string;
  url: string;
  final_url: string | null;
  title: string | null;
  source_category: string;
  category_label: string | null;
  reliability: number;
  origin: "site_crawl" | "search";
  search_query: string | null;
  http_status: number | null;
  fetch_method: "http" | "search_snippet";
  published_at: string | null;
  retrieved_at: string;
  error: string | null;
  chars: number;
}

export interface IcpCriterion {
  key: string;
  label: string;
  max: number;
  score: number | null;
  status: "known" | "unknown";
  anchor_id: string | null;
  anchor_label: string | null;
  evidence_ids: string[];
  rationale: string | null;
  evidence_factor: number | null;
  note: string | null;
}

export interface IcpGate {
  key: string;
  kind: "reject" | "review";
  triggered: boolean;
  detail: string;
  evidence_ids: string[];
}

export interface IcpAssessment {
  id: string;
  version: number;
  score: number;
  known_max: number;
  coverage: number;
  decision: IcpDecision;
  criteria: IcpCriterion[];
  gates: IcpGate[];
  model: string | null;
  prompt_version: string;
  samples: IcpSample[];
  flags: IcpFlag[];
  created_at: string;
  run_id: string | null;
}

export interface CampaignDetail extends Omit<CampaignSummary, "company_count" | "counts"> {
  intake_report: IntakeReport;
  companies: (Pick<CompanyRow, "id" | "domain" | "website_url" | "display_name" | "status"> & {
    raw_input: string;
    source_row: number | null;
    icp: IcpSummary | null;
  })[];
}

export interface CompanyDetail extends CompanyRow {
  campaigns: { id: string; name: string; added_at: string }[];
  runs: RunRef[];
  active_run: RunRef | null;
  evidence: Evidence[];
  documents: ResearchDocument[];
  icp_assessment: IcpAssessment | null;
  rubric: { key: string; label: string; max: number }[];
  intent_assessment: IntentAssessment | null;
  intent_rubric: { key: string; label: string; max: number }[];
  contacts: Contact[];
  active_people_run: RunRef | null;
}

export type IntentBand = "high" | "medium" | "low" | "unknown";

export interface IntentAssessment {
  id: string;
  version: number;
  score: number;
  known_max: number;
  coverage: number;
  band: IntentBand;
  signals: IcpCriterion[];
  top_trigger: string | null;
  model: string | null;
  prompt_version: string;
  created_at: string;
  run_id: string | null;
}

export type ContactRank = "primary" | "alternative" | "rejected";
export type EmailStatus = "not_searched" | "not_found" | "verified" | "risky" | "catch_all" | "unknown" | "invalid" | "suppressed";

export interface ContactSource {
  document_id: string | null;
  url: string | null;
  category: string;
  reliability: number;
  excerpt: string;
  published_at: string | null;
  retrieved_at: string;
}

export interface Contact {
  id: string;
  company_id: string;
  full_name: string;
  title: string;
  role_category: string;
  seniority: string;
  sources: ContactSource[];
  linkedin_url: string | null;
  score: number;
  score_breakdown: { key: string; label: string; max: number; score: number; reason: string }[];
  rank: ContactRank;
  rank_reason: string;
  email: string | null;
  email_status: EmailStatus;
  email_status_help: string;
  email_source: string | null;
  email_checked_at: string | null;
  selected_by_human: boolean;
  created_at: string;
  company?: { id: string; domain: string; display_name: string | null; status: CompanyStatus };
}

export type IntegrationStatus = "not_configured" | "configured" | "connected" | "error" | "disabled";

export interface IntegrationField {
  key: string;
  label: string;
  secret: boolean;
  required: boolean;
  placeholder: string | null;
  help: string | null;
}

export interface Integration {
  key: string;
  name: string;
  capabilities: string[];
  description: string;
  docs_url: string;
  cost_note: string;
  licence: string;
  health_check_note: string;
  available: boolean;
  available_from_milestone: number;
  fields: IntegrationField[];
  status: IntegrationStatus;
  config: Record<string, string>;
  secret_hints: Record<string, string>;
  last_checked_at: string | null;
  last_error: string | null;
  oauth: boolean;
  oauth_connected: boolean;
  oauth_redirect_uri: string | null;
}

export interface AuditEntry {
  id: string;
  created_at: string;
  actor_type: "user" | "agent" | "system";
  actor: { id: string; full_name: string; email: string } | null;
  action: string;
  entity_type: string | null;
  entity_id: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  ip: string | null;
}

export interface RunSummary {
  id: string;
  agent: string;
  status: string;
  subject_type: string | null;
  subject_id: string | null;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  output: Record<string, unknown>;
}

export interface RunDetail extends RunSummary {
  input: Record<string, unknown>;
  events: { seq: number; type: string; message: string; payload: Record<string, unknown>; created_at: string }[];
}

export interface Dashboard {
  companies: { total: number; added_last_7_days: number; by_status: Partial<Record<CompanyStatus, number>> };
  campaigns: { total: number; active: number; by_status: Record<string, number> };
  suppressions: number;
  integrations: { key: string; name: string; capabilities: string[]; available: boolean; status: IntegrationStatus }[];
  usage_this_month: { provider: string; calls: number; cost_usd: number | null }[];
  recent_activity: AuditEntry[];
}

export interface Member {
  user_id: string;
  email: string;
  full_name: string;
  role: Role;
  last_login_at: string | null;
  is_active: boolean;
}

export interface SuppressionEntry {
  id: string;
  email: string | null;
  domain: string | null;
  reason: string;
  note: string | null;
  created_at: string;
}

export type ClaimKind = "positioning" | "product_claim" | "case_study";

export interface ProductClaim {
  id: string;
  kind: ClaimKind;
  title: string;
  statement: string;
  url: string | null;
  active: boolean;
  created_at: string;
  updated_at: string;
}

export interface OutreachSettings {
  sender_name: string;
  sender_title: string;
  sender_company: string;
  signature: string;
  opt_out_line: string;
  meeting_minutes: number;
  daily_send_limit: number;
  follow_up_days: number[];
  footer_preview?: string;
}

export type DraftStatus = "generating" | "needs_review" | "approved" | "rejected" | "sending" | "sent" | "send_failed" | "cancelled" | "failed";
export type DraftKind = "first_touch" | "follow_up_1" | "follow_up_2";

export interface HardFailure { code: string; detail: string }
export interface QualityRow { key: string; label: string; max: number; score: number | null; method: "code" | "judge"; reason: string }

export interface DraftVersion {
  id: string;
  version_no: number;
  to_email: string | null;
  to_name: string;
  contact_id: string;
  subject: string;
  body_text: string;
  content_sha256: string;
  author: "agent" | "human";
  claims: { text: string; refs: string[] }[];
  quality_score: number | null;
  quality_breakdown: QualityRow[];
  hard_failures: HardFailure[];
  model: string | null;
  prompt_version: string | null;
  note: string | null;
  created_at: string;
  learning_rules: { id: string; rule_key: string; version: number; text: string }[];
  approval: { approved_at: string; override_reason: string | null; approved_by: string | null } | null;
}

export interface DraftSummary {
  id: string;
  kind: DraftKind;
  status: DraftStatus;
  error: string | null;
  rejected_reason: string | null;
  created_at: string;
  updated_at: string;
  company: { id: string; domain: string; display_name: string | null };
  contact: { id: string; full_name: string; title: string; email: string | null; email_status: EmailStatus };
  intent_band: IntentBand | null;
  current: { id: string; version_no: number; subject: string; quality_score: number | null; hard_failures: number } | null;
  approval_valid: boolean;
  approval_state: string;
}

export interface BriefHook { ref: string; evidence_id: string; claim: string; excerpt: string; tags: string[]; published_at: string | null; source_url: string | null }

export interface DraftDetail extends Omit<DraftSummary, "contact"> {
  brief: { company?: string; angle?: string; top_trigger?: string | null; hooks?: BriefHook[] };
  versions: DraftVersion[];
  recipient_gate: { verdict: "ok" | "override" | "blocked"; reason: string };
  contact: { id: string; full_name: string; title: string; email: string | null; email_status: EmailStatus; score: number };
  alternatives: { id: string; full_name: string; title: string; email: string | null; email_status: EmailStatus; rank: ContactRank }[];
  run: { id: string; status: string; error: string | null } | null;
  send_check: { ok: boolean; reasons: string[]; mailbox: string | null };
  message: { id: string; status: MessageStatus; error: string | null; occurred_at: string } | null;
  thread_id: string | null;
}

// ---------------------------------------------------------------- M5: mailbox, conversations, follow-ups
export type MessageStatus = "sending" | "sent" | "failed" | "received";
export type ThreadStatus = "active" | "needs_attention" | "interested" | "meeting_booked" | "not_interested" | "opted_out" | "bounced" | "closed";
export type ReplyLabel = "interested" | "meeting_request" | "question" | "not_now" | "not_interested" | "opt_out" | "referral" | "out_of_office" | "auto_reply" | "bounce" | "unclear";
export type FollowUpStatus = "scheduled" | "drafted" | "sent" | "cancelled";

export interface Mailbox {
  connected: boolean;
  account: string | null;
  sent_today: number;
  daily_limit: number;
  timezone: string;
  last_sync: { at: string; threads: number; inbound: number; bounces: number; reconciled: number; errors: string[] } | null;
  unknown_outcomes: number;
}

export interface ReplyClassificationView {
  id: string;
  label: ReplyLabel;
  confidence: number;
  rationale: string;
  evidence: string[];
  details: { return_date?: string; referral_name?: string; referral_email?: string; proposed_times?: string[] };
  classifier: "rule" | "llm" | "human";
  model: string | null;
  action: string;
  needs_review: boolean;
  created_at: string;
}

export interface ThreadSummary {
  id: string;
  subject: string;
  status: ThreadStatus;
  status_reason: string | null;
  mailbox: string;
  last_message_at: string | null;
  last_inbound_at: string | null;
  last_synced_at: string | null;
  company: { id: string; domain: string; display_name: string | null };
  contact: { id: string; full_name: string; title: string; email: string | null } | null;
  label: ReplyClassificationView | null;
  next_follow_up: { id: string; step: number; due_at: string; status: FollowUpStatus; draft_id: string | null } | null;
}

export interface ThreadMessage {
  id: string;
  direction: "outbound" | "inbound";
  status: MessageStatus;
  from_email: string;
  to_email: string;
  subject: string;
  body_text: string;
  occurred_at: string;
  error: string | null;
  manual: boolean;
  classifications: ReplyClassificationView[];
}

export interface FollowUpView {
  id: string;
  step: number;
  due_at: string;
  status: FollowUpStatus;
  cancel_reason: string | null;
  error: string | null;
  draft_id: string | null;
}

export interface ThreadDetail extends ThreadSummary {
  messages: ThreadMessage[];
  follow_ups: FollowUpView[];
}

export interface FollowUpItem extends FollowUpView {
  overdue: boolean;
  thread: { id: string; subject: string; status: ThreadStatus };
  company: { id: string; domain: string; display_name: string | null };
  contact: { full_name: string; title: string } | null;
}

// ---------------------------------------------------------------- M6: meetings and CRM
export type MeetingStatus = "booking" | "booked" | "declined" | "cancelled" | "failed";
export type ProposalStatus = "drafted" | "sent" | "accepted" | "cancelled" | "expired";

export interface MeetingView {
  id: string;
  status: MeetingStatus;
  starts_at: string;
  ends_at: string;
  timezone: string;
  label: string;
  attendee_email: string;
  attendee_response: string | null;
  meet_link: string | null;
  html_link: string | null;
  error: string | null;
  cancel_reason: string | null;
  thread_id: string | null;
  company: { id: string; domain: string; display_name: string | null };
  contact: { full_name: string; title: string } | null;
}

export interface OfferedSlot { start: string; end: string; label: string }

export interface ProposalView {
  id: string;
  status: ProposalStatus;
  slots: OfferedSlot[];
  accepted_slot: number | null;
  draft_id: string | null;
  expires_at: string;
}

export interface SlotsResponse {
  slots: { start: string; label: string }[];
  rules: { minutes: number; buffer_minutes: number; day_start: string; day_end: string; timezone: string };
  proposal: ProposalView | null;
  meetings: MeetingView[];
}

export interface MeetingSettings {
  timezone: string;
  day_start: string;
  day_end: string;
  buffer_minutes: number;
  min_notice_hours: number;
  horizon_days: number;
  slots_to_offer: number;
  meeting_minutes: number;
}

export type CrmEventStatus = "pending" | "sent" | "failed" | "skipped";

export interface CrmOutbox {
  connected: boolean;
  provider: string | null;
  counts: Partial<Record<CrmEventStatus, number>>;
  items: { id: string; kind: string; event: string; status: CrmEventStatus; company: string; attempts: number;
    last_error: string | null; created_at: string; sent_at: string | null; next_attempt_at: string | null }[];
}

// ---------------------------------------------------------------- M7: learning and analytics
export type LearningRuleStatus = "proposed" | "active" | "retired" | "rejected";

export interface LearningRule {
  id: string;
  rule_key: string;
  version: number;
  category: "length" | "subject" | "opening" | "cta" | "phrase";
  text: string;
  proposed_text: string;
  edited: boolean;
  status: LearningRuleStatus;
  support: number;
  evidence: {
    count?: number; companies?: number; phrase?: string;
    examples?: { example_id: string; draft_id: string; company: string; detail: Record<string, unknown> }[];
  };
  decided_by: string | null;
  decided_at: string | null;
  decision_reason: string | null;
  activated_at: string | null;
  retired_at: string | null;
  created_at: string;
  used_in_versions: number;
}

export interface LearningOverview {
  min_support: number;
  max_active: number;
  stats: { approved_drafts: number; edited_examples: number; signals: Record<string, number>; active_rules: number; proposed_rules: number };
  rules: LearningRule[];
  examples: { id: string; draft_id: string; company: string; kind: string; signals: { key: string; category: string }[];
    stats: { words_from?: number; words_to?: number }; created_at: string }[];
}

export interface Analytics {
  days: number;
  since: string;
  generated_at: string;
  funnel: { key: string; label: string; value: number }[];
  rates: Record<"reply" | "positive" | "meeting" | "bounce" | "opt_out" | "qualification", number | null>;
  outcomes: { opted_out: number; bounced: number };
  icp_decisions: Record<string, number>;
  reply_labels: Record<string, number>;
  weekly: { week: string; sent: number; replies: number; meetings: number }[];
  drafting: { approved: number; approved_unedited: number; edit_rate: number | null; avg_approved_quality: number | null;
    avg_first_attempt_quality: number | null; approved_with_override: number };
  campaigns: { id: string; name: string; companies: number; qualified: number; sent: number; replied: number; meetings: number }[];
  spend: { provider: string; calls: number; cost_usd: number | null; estimated: boolean }[];
}
