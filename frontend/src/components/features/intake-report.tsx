"use client";

import { useState } from "react";
import { CheckCircle2, Copy, OctagonX, ShieldBan } from "lucide-react";
import type { IntakeReport } from "@/lib/types";
import { cn } from "@/lib/format";

const TABS = [
  { key: "accepted", label: "Accepted", icon: CheckCircle2, tone: "text-green-600" },
  { key: "duplicates", label: "Duplicates", icon: Copy, tone: "text-amber-600" },
  { key: "invalid", label: "Invalid", icon: OctagonX, tone: "text-red-600" },
  { key: "suppressed", label: "Suppressed", icon: ShieldBan, tone: "text-ink-2" },
] as const;

export function IntakeReportView({ report }: { report: IntakeReport }) {
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>(report.counts.accepted ? "accepted" : "invalid");
  const rows = report[tab];
  return (
    <div>
      <div className="flex flex-wrap gap-1 border-b border-line px-3 pt-2" role="tablist">
        {TABS.map((t) => {
          const n = report[t.key].length;
          const Icon = t.icon;
          return (
            <button
              key={t.key}
              role="tab"
              aria-selected={tab === t.key}
              onClick={() => setTab(t.key)}
              className={cn(
                "-mb-px flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-[13px] transition",
                tab === t.key ? "border-amber-500 font-medium text-ink" : "border-transparent text-muted hover:text-ink",
              )}
            >
              <Icon className={cn("size-3.5", t.tone)} /> {t.label}
              <span className="tabular rounded-full bg-black/[0.05] px-1.5 text-[11px]">{n}</span>
            </button>
          );
        })}
      </div>
      {rows.length === 0 ? (
        <p className="px-5 py-8 text-center text-[13px] text-muted">No rows in this group.</p>
      ) : (
        <div className="max-h-[420px] overflow-auto">
          <table className="w-full text-left text-[13px]">
            <thead className="sticky top-0 bg-[#fbfaf8] text-[12px] text-muted">
              <tr>
                <th className="px-5 py-2 font-medium">Row</th>
                <th className="px-5 py-2 font-medium">Original value</th>
                <th className="px-5 py-2 font-medium">{tab === "accepted" ? "Domain" : "Reason"}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {rows.map((r, i) => (
                <tr key={i}>
                  <td className="tabular px-5 py-2 text-muted">{r.row ?? "—"}</td>
                  <td className="max-w-[320px] truncate px-5 py-2 font-mono text-[12px] text-ink-2" title={r.raw}>{r.raw}</td>
                  <td className="px-5 py-2">
                    {"reason" in r ? (
                      <span className="text-ink-2">{r.reason}{"first_row" in r && r.first_row ? ` (first seen on row ${r.first_row})` : ""}</span>
                    ) : (
                      <span className="font-medium text-ink">
                        {"domain" in r ? r.domain : ""}
                        {"existing_in_workspace" in r && r.existing_in_workspace && <span className="ml-2 text-[12px] font-normal text-muted">already in workspace — linked</span>}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
