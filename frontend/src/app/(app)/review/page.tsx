"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, FileCheck2, Loader2 } from "lucide-react";
import { api, qs } from "@/lib/api";
import type { DraftStatus, DraftSummary } from "@/lib/types";
import { cn, formatDateTime } from "@/lib/format";
import { PageHeader } from "@/components/ui/page-header";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/states";
import { bandMeta, emailMeta } from "@/components/features/contacts";
import { draftStatusMeta } from "@/components/features/drafts";

const FILTERS: (DraftStatus | "")[] = ["needs_review", "approved", "generating", "sent", "rejected", ""];

export default function ReviewQueuePage() {
  const [status, setStatus] = useState<DraftStatus | "">("needs_review");
  const q = useQuery({
    queryKey: ["drafts", status],
    queryFn: () => api<{ items: DraftSummary[]; counts: Partial<Record<DraftStatus, number>> }>(`/drafts${qs({ status: status || undefined })}`),
    refetchInterval: (query) => (query.state.data?.items.some((d) => d.status === "generating") ? 3000 : false),
  });
  const counts = q.data?.counts ?? {};
  const total = Object.values(counts).reduce((a, b) => a + (b ?? 0), 0);
  return (
    <>
      <PageHeader eyebrow="Agents 9 & 10" title="Review Studio"
        description="Every email with its evidence, quality breakdown and hard failures. Nothing is sent without your approval of the exact version." />
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : (
        <Card>
          <div className="flex flex-wrap gap-2 border-b border-line px-5 py-3">
            {FILTERS.map((f) => (
              <button key={f || "all"} onClick={() => setStatus(f)}
                className={cn("rounded-full px-3 py-1 text-[12.5px] font-medium", status === f ? "bg-ink text-white" : "text-muted hover:bg-black/[0.04]")}>
                {f ? draftStatusMeta[f].label : "All"} <span className="tabular opacity-70">{f ? counts[f] ?? 0 : total}</span>
              </button>
            ))}
          </div>
          {q.isPending ? <TableSkeleton /> : q.data.items.length === 0 ? (
            total === 0 ? (
              <EmptyState icon={<FileCheck2 />} title="Nothing awaiting your review">
                Drafts appear here once a researched company has a primary decision-maker, the sender is set in Settings
                and at least one approved Sprinto statement exists. Start a draft from a company&apos;s dossier or a campaign.
              </EmptyState>
            ) : <p className="px-5 py-12 text-center text-[13px] text-muted">No drafts with this status.</p>
          ) : (
            <table className="w-full text-left text-[13.5px]">
              <thead className="border-b border-line text-[12px] text-muted">
                <tr>
                  <th className="px-5 py-2.5 font-medium">Company · recipient</th>
                  <th className="px-5 py-2.5 font-medium">Subject</th>
                  <th className="px-5 py-2.5 font-medium">Quality</th>
                  <th className="px-5 py-2.5 font-medium">Intent</th>
                  <th className="px-5 py-2.5 font-medium">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {q.data.items.map((d) => (
                  <tr key={d.id} className="group hover:bg-canvas/60">
                    <td className="px-5 py-3">
                      <Link href={`/review/${d.id}`} className="font-medium text-ink group-hover:text-amber-700">{d.company.display_name ?? d.company.domain}</Link>
                      <p className="text-[12px] text-muted">{d.contact.full_name} · <span title={d.contact.email ?? ""}>{emailMeta[d.contact.email_status].label}</span></p>
                    </td>
                    <td className="max-w-xs truncate px-5 py-3 text-ink-2">{d.current?.subject ?? <span className="text-faint">—</span>}</td>
                    <td className="px-5 py-3">
                      {d.status === "generating" ? <span className="inline-flex items-center gap-1 text-[12px] text-blue-600"><Loader2 className="size-3 animate-spin" />Drafting</span>
                        : d.current?.quality_score != null ? (
                          <span className="inline-flex items-center gap-2">
                            <span className="tabular font-medium text-ink">{d.current.quality_score.toFixed(0)}</span>
                            {d.current.hard_failures > 0 ? <Badge tone="red"><AlertTriangle className="size-3" />{d.current.hard_failures} hard</Badge>
                              : d.current.quality_score >= 90 ? <CheckCircle2 className="size-4 text-green-600" /> : null}
                          </span>
                        ) : <span className="text-faint">—</span>}
                    </td>
                    <td className="px-5 py-3">{d.intent_band ? <Badge tone={bandMeta[d.intent_band].tone}>{bandMeta[d.intent_band].label}</Badge> : <span className="text-[12px] text-faint">—</span>}</td>
                    <td className="px-5 py-3">
                      <Badge tone={draftStatusMeta[d.status].tone} dot>{draftStatusMeta[d.status].label}</Badge>
                      <p className="mt-0.5 text-[11px] text-faint">{formatDateTime(d.updated_at)}</p>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      )}
    </>
  );
}
