"use client";

import Link from "next/link";
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Building2, Plus, Search } from "lucide-react";
import { api, qs } from "@/lib/api";
import type { CompanyRow } from "@/lib/types";
import { formatDate } from "@/lib/format";
import { PageHeader } from "@/components/ui/page-header";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/states";
import { CompanyStatusBadge } from "@/components/ui/status";
import { IcpCell } from "@/components/features/icp";
import { bandMeta } from "@/components/features/contacts";
import { Badge } from "@/components/ui/badge";

export default function CompaniesPage() {
  const [search, setSearch] = useState("");
  const q = useQuery({
    queryKey: ["companies", search],
    queryFn: () => api<{ total: number; items: CompanyRow[] }>(`/companies${qs({ q: search, limit: 200 })}`),
    placeholderData: keepPreviousData,
  });

  return (
    <>
      <PageHeader eyebrow="Research" title="Company Intelligence" description="One evidence dossier per company: what we know, where it came from, and how it scores against Sprinto's ICP." />
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : (
        <Card>
          <div className="flex items-center gap-3 border-b border-line px-5 py-3">
            <div className="relative max-w-sm flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
              <Input placeholder="Search by domain" aria-label="Search companies" value={search} onChange={(e) => setSearch(e.target.value)} className="h-9 pl-9" />
            </div>
            {q.data && <span className="tabular ml-auto text-[12px] text-muted">{q.data.total} companies</span>}
          </div>
          {q.isPending ? <TableSkeleton /> : q.data.items.length === 0 ? (
            search ? <p className="px-5 py-12 text-center text-[13px] text-muted">No companies match “{search}”.</p> : (
              <EmptyState icon={<Building2 />} title="No companies yet"
                action={<Link href="/campaigns/new"><Button><Plus className="size-4" />Import websites</Button></Link>}>
                Companies appear here after you import them into a campaign. Each one will get an evidence dossier with
                ICP and buying-intent scores you can trace back to their sources.
              </EmptyState>
            )
          ) : (
            <table className="w-full text-left text-[13.5px]">
              <thead className="border-b border-line text-[12px] text-muted">
                <tr>
                  <th className="px-5 py-2.5 font-medium">Company</th>
                  <th className="px-5 py-2.5 font-medium">ICP score</th>
                  <th className="px-5 py-2.5 font-medium">Buying intent</th>
                  <th className="px-5 py-2.5 font-medium">Status</th>
                  <th className="px-5 py-2.5 font-medium">Added</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {q.data.items.map((c) => (
                  <tr key={c.id} className="group hover:bg-canvas/60">
                    <td className="px-5 py-3">
                      <Link href={`/companies/${c.id}`} className="font-medium text-ink group-hover:text-amber-700">{c.display_name ?? c.domain}</Link>
                      {c.display_name && <span className="ml-2 text-[12px] text-muted">{c.domain}</span>}
                    </td>
                    <td className="px-5 py-3"><IcpCell icp={c.icp} /></td>
                    <td className="px-5 py-3">{c.intent ? (
                      <span className="inline-flex items-center gap-2"><span className="tabular font-medium text-ink">{c.intent.score.toFixed(0)}</span><Badge tone={bandMeta[c.intent.band].tone}>{bandMeta[c.intent.band].label}</Badge></span>
                    ) : <span className="text-[12px] text-faint">Not assessed</span>}</td>
                    <td className="px-5 py-3"><CompanyStatusBadge status={c.status} /></td>
                    <td className="px-5 py-3 text-muted">{formatDate(c.created_at)}</td>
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
