"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Repeat } from "lucide-react";
import { api, qs } from "@/lib/api";
import type { FollowUpItem, FollowUpStatus } from "@/lib/types";
import { cn, formatDateTime } from "@/lib/format";
import { can, useSession } from "@/lib/session";
import { PageHeader } from "@/components/ui/page-header";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/states";
import { followUpMeta, threadStatusMeta } from "@/components/features/conversations";

const FILTERS: (FollowUpStatus | "")[] = ["drafted", "scheduled", "sent", "cancelled", ""];

export default function FollowUpsPage() {
  const session = useSession();
  const operate = can.operate(session.data?.role);
  const [status, setStatus] = useState<FollowUpStatus | "">("");
  const q = useQuery({
    queryKey: ["follow-ups", status],
    queryFn: () => api<{ items: FollowUpItem[]; counts: Partial<Record<FollowUpStatus, number>> }>(`/follow-ups${qs({ status: status || undefined })}`),
  });
  const cancel = useMutation({
    mutationFn: (taskId: string) => api(`/follow-ups/${taskId}/cancel`, { method: "POST", json: { reason: "Cancelled from the follow-up list" } }),
    onSuccess: () => q.refetch(),
  });
  const counts = q.data?.counts ?? {};
  const total = Object.values(counts).reduce((a, b) => a + (b ?? 0), 0);
  return (
    <>
      <PageHeader eyebrow="Agent 13" title="Follow-ups"
        description="Due follow-ups are drafted into Review Studio for your approval; none is sent automatically. Any reply, opt-out or bounce cancels the rest." />
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : (
        <Card>
          <div className="flex flex-wrap gap-2 border-b border-line px-5 py-3">
            {FILTERS.map((f) => (
              <button key={f || "all"} onClick={() => setStatus(f)}
                className={cn("rounded-full px-3 py-1 text-[12.5px] font-medium", status === f ? "bg-ink text-white" : "text-muted hover:bg-black/[0.04]")}>
                {f ? followUpMeta[f].label : "All"} <span className="tabular opacity-70">{f ? counts[f] ?? 0 : total}</span>
              </button>
            ))}
          </div>
          {cancel.error && <p className="px-5 py-2 text-[12.5px] text-red-600">{cancel.error.message}</p>}
          {q.isPending ? <TableSkeleton /> : q.data.items.length === 0 ? (
            total === 0 ? (
              <EmptyState icon={<Repeat />} title="No follow-ups scheduled">
                Sending a first email schedules up to two follow-ups (by default 3 and 7 days later, moved to a working
                day; change this in Settings → Outreach). They exist only for emails that were actually sent.
              </EmptyState>
            ) : <p className="px-5 py-12 text-center text-[13px] text-muted">No follow-ups with this status.</p>
          ) : (
            <table className="w-full text-left text-[13.5px]">
              <thead className="border-b border-line text-[12px] text-muted">
                <tr>
                  <th className="px-5 py-2.5 font-medium">Company · contact</th>
                  <th className="px-5 py-2.5 font-medium">Step</th>
                  <th className="px-5 py-2.5 font-medium">Due</th>
                  <th className="px-5 py-2.5 font-medium">Conversation</th>
                  <th className="px-5 py-2.5 font-medium">Status</th>
                  <th className="px-5 py-2.5" />
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {q.data.items.map((f) => (
                  <tr key={f.id} className="hover:bg-canvas/60">
                    <td className="px-5 py-3">
                      <Link href={`/conversations/${f.thread.id}`} className="font-medium text-ink hover:text-amber-700">{f.company.display_name ?? f.company.domain}</Link>
                      <p className="text-[12px] text-muted">{f.contact?.full_name ?? "—"}</p>
                    </td>
                    <td className="px-5 py-3 tabular">#{f.step}</td>
                    <td className={cn("px-5 py-3 text-[12.5px]", f.overdue ? "text-amber-700" : "text-ink-2")}>{formatDateTime(f.due_at)}{f.overdue && " · due"}</td>
                    <td className="px-5 py-3"><Badge tone={threadStatusMeta[f.thread.status].tone}>{threadStatusMeta[f.thread.status].label}</Badge></td>
                    <td className="px-5 py-3">
                      <Badge tone={followUpMeta[f.status].tone} dot>{followUpMeta[f.status].label}</Badge>
                      {(f.cancel_reason || f.error) && <p className="mt-0.5 max-w-xs truncate text-[11px] text-faint" title={f.cancel_reason ?? f.error ?? ""}>{f.cancel_reason ?? f.error}</p>}
                    </td>
                    <td className="px-5 py-3 text-right text-[12.5px]">
                      {f.draft_id && f.status === "drafted" && <Link href={`/review/${f.draft_id}`} className="mr-3 text-amber-700 underline">Review</Link>}
                      {operate && (f.status === "scheduled" || f.status === "drafted") && (
                        <button className="text-muted underline hover:text-ink" onClick={() => cancel.mutate(f.id)}>Cancel</button>
                      )}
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
