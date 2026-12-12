import { Badge, type Tone } from "@/components/ui/badge";
import type { IcpDecision, IcpSummary } from "@/lib/types";

export const decisionMeta: Record<IcpDecision, { tone: Tone; label: string }> = {
  qualified: { tone: "green", label: "Qualified" },
  needs_review: { tone: "amber", label: "Needs review" },
  not_qualified: { tone: "red", label: "Not qualified" },
  insufficient_evidence: { tone: "neutral", label: "Insufficient evidence" },
};

export function DecisionBadge({ decision }: { decision: IcpDecision }) {
  const m = decisionMeta[decision];
  return <Badge tone={m.tone} dot>{m.label}</Badge>;
}

/** Compact score cell for tables. Shows nothing that was not computed. */
export function IcpCell({ icp }: { icp?: IcpSummary | null }) {
  if (!icp) return <span className="text-[12px] text-faint">Not assessed</span>;
  return (
    <span className="inline-flex items-center gap-2">
      <span className="tabular font-medium text-ink">{icp.score.toFixed(1)}</span>
      <span className="text-[11px] text-faint" title="Share of rubric weight with qualifying evidence">{Math.round(icp.coverage * 100)}% known</span>
      <DecisionBadge decision={icp.decision} />
    </span>
  );
}
