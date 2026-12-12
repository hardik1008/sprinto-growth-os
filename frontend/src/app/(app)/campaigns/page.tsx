"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { FileSpreadsheet, Layers, Plus, Type } from "lucide-react";
import { api } from "@/lib/api";
import type { CampaignSummary } from "@/lib/types";
import { formatDateTime, humanize } from "@/lib/format";
import { PageHeader } from "@/components/ui/page-header";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/states";
import { can, useSession } from "@/lib/session";

export default function CampaignsPage() {
  const session = useSession();
  const q = useQuery({ queryKey: ["campaigns"], queryFn: () => api<CampaignSummary[]>("/campaigns") });
  const canCreate = can.operate(session.data?.role);
  const newBtn = canCreate ? <Link href="/campaigns/new"><Button><Plus className="size-4" />New campaign</Button></Link> : null;

  return (
    <>
      <PageHeader eyebrow="Intake" title="Campaigns" description="Each campaign is one batch of company websites — usually this week's list." actions={newBtn} />
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : (
        <Card>
          {q.isPending ? <TableSkeleton /> : q.data.length === 0 ? (
            <EmptyState icon={<Layers />} title="No campaigns yet" action={newBtn}>
              Create a campaign by pasting company websites or uploading a CSV or Excel file. Invalid and duplicate rows are
              reported back to you, never silently dropped.
            </EmptyState>
          ) : (
            <table className="w-full text-left text-[13.5px]">
              <thead className="border-b border-line text-[12px] text-muted">
                <tr>
                  <th className="px-5 py-3 font-medium">Campaign</th>
                  <th className="px-5 py-3 font-medium">Source</th>
                  <th className="px-5 py-3 text-right font-medium">Companies</th>
                  <th className="px-5 py-3 text-right font-medium">Rejected rows</th>
                  <th className="px-5 py-3 font-medium">Status</th>
                  <th className="px-5 py-3 font-medium">Created</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {q.data.map((c) => {
                  const rejected = (c.counts.invalid ?? 0) + (c.counts.duplicates ?? 0) + (c.counts.suppressed ?? 0);
                  return (
                    <tr key={c.id} className="group hover:bg-canvas/60">
                      <td className="px-5 py-3.5">
                        <Link href={`/campaigns/${c.id}`} className="font-medium text-ink group-hover:text-amber-700">{c.name}</Link>
                      </td>
                      <td className="px-5 py-3.5 text-muted">
                        <span className="inline-flex items-center gap-1.5">
                          {c.source === "manual" ? <Type className="size-3.5" /> : <FileSpreadsheet className="size-3.5" />}
                          {c.source_filename ?? "Pasted list"}
                        </span>
                      </td>
                      <td className="tabular px-5 py-3.5 text-right text-ink">{c.company_count}</td>
                      <td className="tabular px-5 py-3.5 text-right text-muted">{rejected}</td>
                      <td className="px-5 py-3.5"><Badge>{humanize(c.status)}</Badge></td>
                      <td className="px-5 py-3.5 text-muted">{formatDateTime(c.created_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </Card>
      )}
    </>
  );
}
