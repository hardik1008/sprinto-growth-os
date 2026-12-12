"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, FileSpreadsheet, Type, UploadCloud } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { IntakeReport } from "@/lib/types";
import { cn } from "@/lib/format";
import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Field, Input, Textarea } from "@/components/ui/field";
import { IntakeReportView } from "@/components/features/intake-report";

function defaultName() {
  return `Week of ${new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric" }).format(new Date())}`;
}

export default function NewCampaignPage() {
  const qc = useQueryClient();
  const [mode, setMode] = useState<"paste" | "file">("paste");
  const [name, setName] = useState(defaultName);
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ id?: string; report: IntakeReport; failed: boolean } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const lineCount = text.split(/[\n,;\t]+/).map((s) => s.trim()).filter(Boolean).length;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setResult(null);
    if (!name.trim()) return setError("Give the campaign a name");
    if (mode === "paste" && !text.trim()) return setError("Paste at least one website");
    if (mode === "file" && !file) return setError("Choose a .csv or .xlsx file");
    setBusy(true);
    try {
      let res: { id: string; report: IntakeReport };
      if (mode === "paste") {
        res = await api("/campaigns/paste", { method: "POST", json: { name, websites: text } });
      } else {
        const fd = new FormData();
        fd.set("name", name);
        fd.set("file", file!);
        res = await api("/campaigns/upload", { method: "POST", body: fd });
      }
      setResult({ ...res, failed: false });
      qc.invalidateQueries({ queryKey: ["campaigns"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["companies"] });
    } catch (err) {
      if (err instanceof ApiError && err.detail && typeof err.detail === "object" && "report" in err.detail && (err.detail as { report: IntakeReport | null }).report) {
        setResult({ report: (err.detail as { report: IntakeReport }).report, failed: true });
      }
      setError(err instanceof Error ? err.message : "Import failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Link href="/campaigns" className="mb-4 inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink"><ArrowLeft className="size-3.5" /> Campaigns</Link>
      <PageHeader eyebrow="Agent 1 · Campaign intake" title="Import company websites" description="Websites are normalised to their registrable domain, validated against the Public Suffix List and de-duplicated within this list and across your workspace." />

      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <form onSubmit={submit} className="space-y-5 p-5">
            <Field label="Campaign name" htmlFor="name"><Input id="name" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} /></Field>
            <div className="inline-flex rounded-lg border border-line bg-canvas p-0.5" role="tablist">
              {([["paste", "Paste websites", Type], ["file", "Upload CSV / Excel", FileSpreadsheet]] as const).map(([k, label, Icon]) => (
                <button type="button" key={k} role="tab" aria-selected={mode === k} onClick={() => setMode(k)}
                  className={cn("flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[13px]", mode === k ? "bg-surface font-medium text-ink shadow-card" : "text-muted hover:text-ink")}>
                  <Icon className="size-3.5" />{label}
                </button>
              ))}
            </div>
            {mode === "paste" ? (
              <Field label="Websites" htmlFor="websites" hint={lineCount ? `${lineCount} value${lineCount === 1 ? "" : "s"} detected` : "One per line, or separated by commas or semicolons."}>
                <Textarea id="websites" rows={11} value={text} onChange={(e) => setText(e.target.value)} className="font-mono text-[13px]" spellCheck={false} />
              </Field>
            ) : (
              <div>
                <input ref={fileRef} type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" className="sr-only" id="file"
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
                <label htmlFor="file"
                  className="flex cursor-pointer flex-col items-center rounded-xl border border-dashed border-line-strong bg-canvas/50 px-6 py-10 text-center transition hover:border-amber-500 hover:bg-amber-50/40">
                  <UploadCloud className="mb-3 size-6 text-amber-600" />
                  <span className="text-[14px] font-medium text-ink">{file ? file.name : "Choose a file"}</span>
                  <span className="mt-1 text-[12px] text-muted">{file ? `${(file.size / 1024).toFixed(1)} KB` : ".csv or .xlsx · up to 2 MB · 500 rows"}</span>
                </label>
                <p className="mt-2 text-[12px] text-muted">The column named <code>website</code>, <code>url</code> or <code>domain</code> is used; otherwise the first column that looks like websites. For Excel, the first sheet is read.</p>
              </div>
            )}
            {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-[13px] text-red-600" role="alert">{error}</p>}
            <div className="flex items-center justify-end gap-2 border-t border-line pt-4">
              <Link href="/campaigns"><Button type="button" variant="ghost">Cancel</Button></Link>
              <Button type="submit" loading={busy}>Import</Button>
            </div>
          </form>
        </Card>
        <div className="space-y-4 lg:col-span-2">
          <Card className="p-5 text-[13px] leading-relaxed text-ink-2">
            <h3 className="mb-2 text-[14px] font-semibold text-ink">What happens on import</h3>
            <ol className="list-decimal space-y-1.5 pl-4 marker:text-faint">
              <li><code>https://www.acme.io/pricing</code> becomes <code>acme.io</code>.</li>
              <li>Rows that are not company websites (social profiles, emails, IPs, unknown TLDs) are rejected with a reason.</li>
              <li>Companies already in your workspace are linked, not duplicated.</li>
              <li>Domains on your suppression list are skipped.</li>
              <li>The original value and row number are stored for every company.</li>
            </ol>
          </Card>
        </div>
      </div>

      {result && (
        <Card className="mt-6">
          <CardHeader
            title={result.failed ? "Nothing was imported" : "Import complete"}
            description={result.failed ? "No row contained a usable company website. Review the reasons below." :
              `${result.report.counts.accepted} companies linked (${result.report.counts.new_companies} new, ${result.report.counts.already_in_workspace} already in workspace) from ${result.report.total_rows} rows.`}
            action={result.id ? <Link href={`/campaigns/${result.id}`}><Button size="sm" variant="secondary">Open campaign</Button></Link> : null}
          />
          <IntakeReportView report={result.report} />
        </Card>
      )}
    </>
  );
}
