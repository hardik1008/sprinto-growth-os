"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Inbox } from "lucide-react";
import { api, qs } from "@/lib/api";
import type { ThreadStatus, ThreadSummary } from "@/lib/types";
import { cn, formatDateTime } from "@/lib/format";
import { can, useSession } from "@/lib/session";
import { PageHeader } from "@/components/ui/page-header";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/states";
import { MailboxBar, followUpMeta, labelMeta, threadStatusMeta } from "@/components/features/conversations";

const FILTERS: (ThreadStatus | "")[] = ["needs_attention", "interested", "active", "meeting_booked", "not_interested", "opted_out", "bounced", "closed", ""];

export default function ConversationsPage() {
  const session = useSession();
  const [status, setStatus] = useState<ThreadStatus | "">("");
  const q = useQuery({
    queryKey: ["threads", status],
    queryFn: () => api<{ items: ThreadSummary[]; counts: Partial<Record<ThreadStatus, number>> }>(`/threads${qs({ status: status || undefined })}`),
    refetchInterval: 60_000,
  });
  const counts = q.data?.counts ?? {};
  const total = Object.values(counts).reduce((a, b) => a + (b ?? 0), 0);
  return (
    <>
      <PageHeader eyebrow="Agent 12" title="Conversations"
        description="Every sent email and its replies. Opt-outs and bounces are acted on at once; anything unclear or low-confidence waits for you." />
      <MailboxBar canSync={can.operate(session.data?.role)} />
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : (
        <Card>
          <div className="flex flex-wrap gap-2 border-b border-line px-5 py-3">
            {FILTERS.map((f) => (
              <button key={f || "all"} onClick={() => setStatus(f)}
                className={cn("rounded-full px-3 py-1 text-[12.5px] font-medium", status === f ? "bg-ink text-white" : "text-muted hover:bg-black/[0.04]")}>
                {f ? threadStatusMeta[f].label : "All"} <span className="tabular opacity-70">{f ? counts[f] ?? 0 : total}</span>
              </button>
            ))}
          </div>
          {q.isPending ? <TableSkeleton /> : q.data.items.length === 0 ? (
            total === 0 ? (
              <EmptyState icon={<Inbox />} title="No conversations yet">
                A conversation starts when an approved email is sent from the connected Google mailbox. Replies are
                fetched every few minutes, or with Sync now.
              </EmptyState>
            ) : <p className="px-5 py-12 text-center text-[13px] text-muted">No conversations with this status.</p>
          ) : (
            <table className="w-full text-left text-[13.5px]">
              <thead className="border-b border-line text-[12px] text-muted">
                <tr>
                  <th className="px-5 py-2.5 font-medium">Company · contact</th>
                  <th className="px-5 py-2.5 font-medium">Latest reply</th>
                  <th className="px-5 py-2.5 font-medium">Next follow-up</th>
                  <th className="px-5 py-2.5 font-medium">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {q.data.items.map((t) => (
                  <tr key={t.id} className="group hover:bg-canvas/60">
                    <td className="px-5 py-3">
                      <Link href={`/conversations/${t.id}`} className="font-medium text-ink group-hover:text-amber-700">{t.company.display_name ?? t.company.domain}</Link>
                      <p className="max-w-xs truncate text-[12px] text-muted">{t.contact?.full_name ?? "—"} · {t.subject}</p>
                    </td>
                    <td className="px-5 py-3">
                      {t.label ? (
                        <span className="flex flex-wrap items-center gap-1.5">
                          <Badge tone={labelMeta[t.label.label].tone}>{labelMeta[t.label.label].label}</Badge>
                          <span className="text-[11.5px] text-faint">{t.label.classifier === "llm" ? `${Math.round(t.label.confidence * 100)}%` : t.label.classifier}</span>
                          {t.label.needs_review && <Badge tone="amber">check</Badge>}
                        </span>
                      ) : <span className="text-[12px] text-faint">No reply</span>}
                    </td>
                    <td className="px-5 py-3 text-[12.5px] text-ink-2">
                      {t.next_follow_up ? <>{`#${t.next_follow_up.step} · ${formatDateTime(t.next_follow_up.due_at)}`} <Badge tone={followUpMeta[t.next_follow_up.status].tone} className="ml-1">{followUpMeta[t.next_follow_up.status].label}</Badge></> : <span className="text-faint">—</span>}
                    </td>
                    <td className="px-5 py-3">
                      <Badge tone={threadStatusMeta[t.status].tone} dot>{threadStatusMeta[t.status].label}</Badge>
                      <p className="mt-0.5 text-[11px] text-faint">{t.last_message_at ? formatDateTime(t.last_message_at) : ""}</p>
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
