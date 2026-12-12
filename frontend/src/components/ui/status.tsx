import { Badge, type Tone } from "./badge";
import type { CompanyStatus, IntegrationStatus } from "@/lib/types";
import { humanize } from "@/lib/format";

const companyTone: Partial<Record<CompanyStatus, Tone>> = {
  pending: "neutral",
  researching: "blue",
  qualifying: "blue",
  qualified: "green",
  needs_review: "amber",
  disqualified: "red",
  research_failed: "red",
  insufficient_evidence: "amber",
  awaiting_review: "amber",
  approved: "green",
  sent: "green",
  replied: "green",
  meeting_booked: "green",
  opted_out: "red",
};

const companyLabel: Partial<Record<CompanyStatus, string>> = {
  pending: "Not yet researched",
};

export function CompanyStatusBadge({ status }: { status: CompanyStatus }) {
  return <Badge tone={companyTone[status] ?? "neutral"} dot>{companyLabel[status] ?? humanize(status)}</Badge>;
}

const integrationMeta: Record<IntegrationStatus, { tone: Tone; label: string }> = {
  not_configured: { tone: "neutral", label: "Not connected" },
  configured: { tone: "amber", label: "Saved · not tested" },
  connected: { tone: "green", label: "Connected" },
  error: { tone: "red", label: "Connection failed" },
  disabled: { tone: "neutral", label: "Disabled" },
};

export function IntegrationStatusBadge({ status }: { status: IntegrationStatus }) {
  const m = integrationMeta[status];
  return <Badge tone={m.tone} dot>{m.label}</Badge>;
}

export function RunStatusBadge({ status }: { status: string }) {
  const tone: Tone = status === "succeeded" ? "green" : status === "failed" ? "red" : status === "running" ? "blue" : "neutral";
  return <Badge tone={tone} dot>{humanize(status)}</Badge>;
}
