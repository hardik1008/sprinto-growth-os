import { Badge, type Tone } from "@/components/ui/badge";
import type { IcpDecision, IcpFlag, IcpSummary } from "@/lib/types";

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

export const flagMeta: Record<IcpFlag, { label: string; help: string }> = {
  split_decision: { label: "Samples disagreed", help: "Independent scoring samples reached different decisions, so a person should decide." },
  near_threshold: { label: "Near a band edge", help: "The score is within 5 points of 65 or 80; small changes in evidence could change the decision." },
  partial_samples: { label: "Some samples failed", help: "One scoring call failed; the result rests on the samples that succeeded." },
};

/** Compact score cell for tables. Shows nothing that was not computed. */
export function IcpCell({ icp }: { icp?: IcpSummary | null }) {
  if (!icp) return <span className="text-[12px] text-faint">Not assessed</span>;
  return (
    <span className="inline-flex items-center gap-2">
      <span className="tabular font-medium text-ink">{icp.score.toFixed(1)}</span>
      <span className="text-[11px] text-faint" title="Share of rubric weight with qualifying evidence">{Math.round(icp.coverage * 100)}% known</span>
      <DecisionBadge decision={icp.decision} />
      {icp.flags?.includes("near_threshold") && (
        <span className="text-[11px] text-amber-700" title={flagMeta.near_threshold.help}>near edge</span>
      )}
    </span>
  );
}
