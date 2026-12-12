"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, Users } from "lucide-react";
import { api, qs } from "@/lib/api";
import type { Contact, ContactRank, EmailStatus } from "@/lib/types";
import { useSession, can } from "@/lib/session";
import { PageHeader } from "@/components/ui/page-header";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/states";
import { ContactRow, emailMeta, rankMeta } from "@/components/features/contacts";
import { cn } from "@/lib/format";

type ListResponse = { total: number; counts: Partial<Record<ContactRank, number>>; items: Contact[] };

export default function DecisionMakersPage() {
  const [rank, setRank] = useState<ContactRank | "">("primary");
  const [emailStatus, setEmailStatus] = useState<EmailStatus | "">("");
  const session = useSession();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["contacts", rank, emailStatus],
    queryFn: () => api<ListResponse>(`/contacts${qs({ rank: rank || undefined, email_status: emailStatus || undefined })}`),
  });
  const counts = q.data?.counts ?? {};
  const totalAll = Object.values(counts).reduce((a, b) => a + (b ?? 0), 0);

  return (
    <>
      <PageHeader eyebrow="Agents 6 & 7" title="Decision Makers"
        description="The people with real influence over a compliance purchase, why each was chosen, and what is known about their email address." />
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : (
        <Card>
          <div className="flex flex-wrap items-center gap-2 border-b border-line px-5 py-3">
            {(["primary", "alternative", "rejected", ""] as const).map((r) => (
              <button key={r || "all"} onClick={() => setRank(r)}
                className={cn("rounded-full px-3 py-1 text-[12.5px] font-medium", rank === r ? "bg-ink text-white" : "text-muted hover:bg-black/[0.04]")}>
                {r ? rankMeta[r].label : "All"} <span className="tabular opacity-70">{r ? counts[r] ?? 0 : totalAll}</span>
              </button>
            ))}
            <select aria-label="Email status" value={emailStatus} onChange={(e) => setEmailStatus(e.target.value as EmailStatus | "")}
              className="ml-auto h-8 rounded-lg border border-line bg-white px-2 text-[12.5px] text-ink-2">
              <option value="">Any email status</option>
              {(Object.keys(emailMeta) as EmailStatus[]).map((s) => <option key={s} value={s}>{emailMeta[s].label}</option>)}
            </select>
          </div>
          {q.isPending ? <TableSkeleton /> : q.data.items.length === 0 ? (
            totalAll === 0 ? (
              <EmptyState icon={<Users />} title="No decision-makers identified"
                action={<Link href="/companies"><Button variant="secondary"><Building2 className="size-4" />Company Intelligence</Button></Link>}>
                People are found after a company has been researched and qualified: only from cited public sources or a
                connected provider, scored on problem ownership, authority, seniority, stage fit, current employment and
                identity confidence. Nobody is guessed.
              </EmptyState>
            ) : <p className="px-5 py-12 text-center text-[13px] text-muted">No contacts match these filters.</p>
          ) : (
            <ul className="divide-y divide-line">
              {q.data.items.map((c) => (
                <ContactRow key={c.id} c={c} showCompany canOperate={can.operate(session.data?.role)}
                  invalidate={() => qc.invalidateQueries({ queryKey: ["contacts"] })} />
              ))}
            </ul>
          )}
        </Card>
      )}
    </>
  );
}
