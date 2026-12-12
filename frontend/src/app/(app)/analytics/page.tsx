"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { BarChart3 } from "lucide-react";
import { api } from "@/lib/api";
import type { Analytics } from "@/lib/types";
import { cn, formatDate, humanize } from "@/lib/format";
import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";

const RANGES = [30, 90, 180, 365];

function pct(v: number | null) {
  return v === null ? "—" : `${(v * 100).toFixed(v < 0.1 ? 1 : 0)}%`;
}

// Single-series horizontal bars: one hue, value labels in text ink, hover shows the step-to-step conversion.
function Funnel({ steps }: { steps: Analytics["funnel"] }) {
  const max = Math.max(1, ...steps.map((s) => s.value));
  return (
    <ul className="space-y-2.5 p-5" role="list">
      {steps.map((s, i) => {
        const prev = i > 0 ? steps[i - 1].value : null;
        const conv = prev ? s.value / prev : null;
        return (
          <li key={s.key} className="group grid grid-cols-[180px_1fr_64px] items-center gap-3 text-[13px]"
            title={prev !== null ? `${s.label}: ${s.value} (${pct(conv)} of previous step)` : `${s.label}: ${s.value}`}>
            <span className="truncate text-ink-2">{s.label}</span>
            <span className="relative h-5 rounded-r bg-black/[0.03]">
              <span className="absolute inset-y-0 left-0 rounded-r-[4px] bg-amber-500 transition-[width] group-hover:bg-amber-600"
                style={{ width: `${(s.value / max) * 100}%`, minWidth: s.value ? 2 : 0 }} />
            </span>
            <span className="tabular text-right text-ink">{s.value}{prev !== null && <span className="ml-1 text-[11px] text-faint">{pct(conv)}</span>}</span>
          </li>
        );
      })}
    </ul>
  );
}

// One small bar chart per measure (small multiples, never a shared or second axis).
function WeeklyBars({ weekly, field, label }: { weekly: Analytics["weekly"]; field: "sent" | "replies" | "meetings"; label: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(1, ...weekly.map((w) => w[field]));
  const total = weekly.reduce((a, w) => a + w[field], 0);
  const h = hover !== null ? weekly[hover] : null;
  return (
    <div className="p-5">
      <div className="mb-3 flex items-baseline justify-between">
        <p className="text-[13px] font-medium text-ink">{label}</p>
        <p className="tabular text-[12px] text-muted">{h ? `Week of ${formatDate(h.week)}: ${h[field]}` : `${total} in range`}</p>
      </div>
      <div className="flex h-28 items-end gap-[2px] border-b border-line" onMouseLeave={() => setHover(null)}>
        {weekly.map((w, i) => (
          <div key={w.week} className="flex h-full flex-1 cursor-default items-end" onMouseEnter={() => setHover(i)}
            aria-label={`Week of ${w.week}: ${w[field]}`}>
            <div className={cn("w-full rounded-t-[4px]", hover === i ? "bg-amber-600" : "bg-amber-500")}
              style={{ height: `${(w[field] / max) * 100}%`, minHeight: w[field] ? 2 : 0 }} />
          </div>
        ))}
      </div>
      <div className="mt-1 flex justify-between text-[11px] text-faint">
        <span>{formatDate(weekly[0].week)}</span><span>{formatDate(weekly[weekly.length - 1].week)}</span>
      </div>
    </div>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <Card className="px-5 py-4">
      <p className="text-[12px] text-muted">{label}</p>
      <p className="tabular mt-1 text-2xl font-semibold text-ink">{value}</p>
      {hint && <p className="mt-0.5 text-[11.5px] text-faint">{hint}</p>}
    </Card>
  );
}

export default function AnalyticsPage() {
  const [days, setDays] = useState(90);
  const q = useQuery({ queryKey: ["analytics", days], queryFn: () => api<Analytics>(`/analytics?days=${days}`) });
  const d = q.data;
  const empty = d && d.funnel.every((s) => s.value === 0);
  return (
    <>
      <PageHeader eyebrow="Measure" title="Analytics"
        description="Computed from this workspace's own records each time you open it. Nothing is estimated; a rate with nothing to divide by shows “—”."
        actions={
          <div className="flex gap-1 rounded-full border border-line bg-surface p-1">
            {RANGES.map((r) => (
              <button key={r} onClick={() => setDays(r)}
                className={cn("rounded-full px-3 py-1 text-[12.5px] font-medium", days === r ? "bg-ink text-white" : "text-muted hover:text-ink")}>{r} days</button>
            ))}
          </div>
        } />
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !d ? (
        <div className="space-y-4"><Skeleton className="h-24" /><Skeleton className="h-72" /></div>
      ) : empty ? (
        <Card>
          <EmptyState icon={<BarChart3 />} title={`No activity in the last ${days} days`}>
            Numbers appear here as companies are imported, researched, contacted and booked. Nothing is shown until it has happened.
          </EmptyState>
        </Card>
      ) : (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <Stat label="Qualification rate" value={pct(d.rates.qualification)} hint="of companies scored" />
            <Stat label="Reply rate" value={pct(d.rates.reply)} hint="of first emails sent" />
            <Stat label="Interested" value={pct(d.rates.positive)} hint="of first emails sent" />
            <Stat label="Meeting rate" value={pct(d.rates.meeting)} hint="of first emails sent" />
            <Stat label="Bounces · opt-outs" value={`${d.outcomes.bounced} · ${d.outcomes.opted_out}`} hint={`${pct(d.rates.bounce)} · ${pct(d.rates.opt_out)}`} />
          </div>

          <div className="grid gap-6 lg:grid-cols-5">
            <Card className="lg:col-span-3">
              <CardHeader title="Pipeline funnel" description="Companies added in this period, and the first emails sent in it. Percentages are of the previous step." />
              <Funnel steps={d.funnel} />
            </Card>
            <Card className="lg:col-span-2">
              <CardHeader title="Drafting" description="Approved first emails and follow-ups in this period." />
              <dl className="grid grid-cols-2 gap-x-4 gap-y-3 p-5 text-[13px]">
                {([
                  ["Approved", String(d.drafting.approved)],
                  ["Approved without edits", String(d.drafting.approved_unedited)],
                  ["Edited before approval", pct(d.drafting.edit_rate)],
                  ["Approved with a written override", String(d.drafting.approved_with_override)],
                  ["Avg quality, first attempt", d.drafting.avg_first_attempt_quality?.toFixed(1) ?? "—"],
                  ["Avg quality, approved", d.drafting.avg_approved_quality?.toFixed(1) ?? "—"],
                ] as const).map(([k, v]) => (
                  <div key={k}><dt className="text-[12px] text-muted">{k}</dt><dd className="tabular text-ink">{v}</dd></div>
                ))}
              </dl>
              {Object.keys(d.reply_labels).length > 0 && (
                <div className="border-t border-line p-5">
                  <p className="mb-2 text-[12px] text-muted">Replies by label</p>
                  <ul className="space-y-1 text-[12.5px]">
                    {Object.entries(d.reply_labels).sort((a, b) => b[1] - a[1]).map(([k, v]) => (
                      <li key={k} className="flex justify-between"><span className="text-ink-2">{humanize(k)}</span><span className="tabular text-ink">{v}</span></li>
                    ))}
                  </ul>
                </div>
              )}
            </Card>
          </div>

          {d.weekly.length > 0 && (
            <Card>
              <CardHeader title="Weekly activity" description="Weeks start on Monday. Hover a bar for the count." />
              <div className="grid divide-y divide-line md:grid-cols-3 md:divide-x md:divide-y-0">
                <WeeklyBars weekly={d.weekly} field="sent" label="Emails sent" />
                <WeeklyBars weekly={d.weekly} field="replies" label="Replies" />
                <WeeklyBars weekly={d.weekly} field="meetings" label="Meetings booked" />
              </div>
            </Card>
          )}

          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader title="Campaigns" description="Campaigns created in this period." />
              {d.campaigns.length === 0 ? <p className="px-5 py-8 text-center text-[13px] text-muted">No campaigns in this period.</p> : (
                <table className="w-full text-left text-[13px]">
                  <thead className="border-b border-line text-[12px] text-muted">
                    <tr>{["Campaign", "Companies", "Qualified", "Sent", "Replied", "Meetings"].map((h, i) => <th key={h} className={cn("px-4 py-2 font-medium", i > 0 && "text-right")}>{h}</th>)}</tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {d.campaigns.map((c) => (
                      <tr key={c.id}>
                        <td className="px-4 py-2 text-ink">{c.name}</td>
                        {[c.companies, c.qualified, c.sent, c.replied, c.meetings].map((v, i) => <td key={i} className="tabular px-4 py-2 text-right text-ink-2">{v}</td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
            <Card>
              <CardHeader title="Provider usage" description="Calls recorded by each provider adapter. Costs are the providers' list prices where known; estimates are marked." />
              {d.spend.length === 0 ? <p className="px-5 py-8 text-center text-[13px] text-muted">No provider calls in this period.</p> : (
                <table className="w-full text-left text-[13px]">
                  <thead className="border-b border-line text-[12px] text-muted">
                    <tr><th className="px-4 py-2 font-medium">Provider</th><th className="px-4 py-2 text-right font-medium">Calls</th><th className="px-4 py-2 text-right font-medium">Cost (USD)</th></tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {d.spend.map((s) => (
                      <tr key={s.provider}>
                        <td className="px-4 py-2 text-ink">{humanize(s.provider)}</td>
                        <td className="tabular px-4 py-2 text-right text-ink-2">{s.calls}</td>
                        <td className="tabular px-4 py-2 text-right text-ink-2">{s.cost_usd === null ? "—" : `${s.estimated ? "≈ " : ""}$${s.cost_usd.toFixed(2)}`}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
