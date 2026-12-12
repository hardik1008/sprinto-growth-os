"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ExternalLink, Mail, Star } from "lucide-react";
import { api } from "@/lib/api";
import type { Contact, ContactRank, EmailStatus, IntentAssessment, IntentBand } from "@/lib/types";
import { cn, formatDate } from "@/lib/format";
import { Badge, type Tone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Textarea } from "@/components/ui/field";
import { can, useSession } from "@/lib/session";

export const emailMeta: Record<EmailStatus, { tone: Tone; label: string }> = {
  not_searched: { tone: "neutral", label: "Not searched" },
  not_found: { tone: "neutral", label: "Not found" },
  verified: { tone: "green", label: "Verified" },
  risky: { tone: "amber", label: "Risky" },
  catch_all: { tone: "amber", label: "Catch-all" },
  unknown: { tone: "neutral", label: "Unknown" },
  invalid: { tone: "red", label: "Invalid" },
  suppressed: { tone: "red", label: "Suppressed" },
};

export const rankMeta: Record<ContactRank, { tone: Tone; label: string }> = {
  primary: { tone: "green", label: "Primary" },
  alternative: { tone: "blue", label: "Alternative" },
  rejected: { tone: "neutral", label: "Not chosen" },
};

export const bandMeta: Record<IntentBand, { tone: Tone; label: string }> = {
  high: { tone: "green", label: "High intent" },
  medium: { tone: "amber", label: "Medium intent" },
  low: { tone: "neutral", label: "Low intent" },
  unknown: { tone: "neutral", label: "Intent unknown" },
};

export function EmailBadge({ c }: { c: Contact }) {
  const m = emailMeta[c.email_status];
  return <span title={c.email_status_help}><Badge tone={m.tone} dot>{m.label}</Badge></span>;
}

function hostOf(url: string | null) {
  if (!url) return "";
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; }
}

export function ContactRow({ c, canOperate, invalidate, showCompany }: {
  c: Contact; canOperate: boolean; invalidate: () => void; showCompany?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [primaryOpen, setPrimaryOpen] = useState(false);
  const [reason, setReason] = useState("");
  const qc = useQueryClient();
  const find = useMutation({
    mutationFn: () => api<Contact & { note: string }>(`/contacts/${c.id}/find-email`, { method: "POST" }),
    onSuccess: () => { invalidate(); qc.invalidateQueries({ queryKey: ["contacts"] }); },
  });
  const makePrimary = useMutation({
    mutationFn: () => api(`/contacts/${c.id}/make-primary`, { method: "POST", json: { reason } }),
    onSuccess: () => { setPrimaryOpen(false); setReason(""); invalidate(); qc.invalidateQueries({ queryKey: ["contacts"] }); },
  });
  const session = useSession();
  const admin = can.administer(session.data?.role);
  const [eraseOpen, setEraseOpen] = useState(false);
  const [eraseReason, setEraseReason] = useState("");
  const [confirmName, setConfirmName] = useState("");
  const erase = useMutation({
    mutationFn: () => api(`/contacts/${c.id}/erase`, { method: "POST", json: { reason: eraseReason, confirm_name: confirmName } }),
    onSuccess: () => { setEraseOpen(false); invalidate(); qc.invalidateQueries({ queryKey: ["contacts"] }); },
  });
  const blocked = c.score_breakdown.some((r) => (r.key === "current_employment" && r.score === 0) || (r.key === "identity_confidence" && r.score < 3));
  return (
    <li className={cn("px-5 py-3.5", c.rank === "rejected" && "opacity-70")}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-[14px] font-medium text-ink">{c.full_name}</p>
            <Badge tone={rankMeta[c.rank].tone}>{rankMeta[c.rank].label}</Badge>
            {c.selected_by_human && <Badge tone="blue">Chosen by reviewer</Badge>}
          </div>
          <p className="mt-0.5 text-[12.5px] text-muted">
            {c.title}
            {showCompany && c.company && <> · <a href={`/companies/${c.company.id}`} className="hover:text-ink">{c.company.display_name ?? c.company.domain}</a></>}
          </p>
          <p className="mt-1 text-[12px] text-muted">{c.rank_reason}</p>
        </div>
        <div className="shrink-0 text-right">
          <span className="tabular text-[14px] font-semibold text-ink">{c.score.toFixed(0)}<span className="font-normal text-faint"> / 100</span></span>
          <div className="mt-1.5 flex items-center justify-end gap-2">
            {c.email && <span className="font-mono text-[12px] text-ink-2">{c.email}</span>}
            <EmailBadge c={c} />
          </div>
        </div>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <button onClick={() => setOpen(!open)} className="inline-flex items-center gap-1 text-[12px] font-medium text-amber-700 hover:text-amber-800">
          <ChevronDown className={cn("size-3 transition-transform", open && "rotate-180")} />Why this score · {c.sources.length} source{c.sources.length === 1 ? "" : "s"}
        </button>
        {c.linkedin_url && <a href={c.linkedin_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-[12px] text-muted hover:text-ink">LinkedIn<ExternalLink className="size-3" /></a>}
        {canOperate && c.rank !== "rejected" && ["not_searched", "unknown", "not_found"].includes(c.email_status) && (
          <Button size="sm" variant="secondary" onClick={() => find.mutate()} loading={find.isPending}><Mail className="size-3.5" />Find email</Button>
        )}
        {canOperate && c.rank !== "primary" && !blocked && (
          <Button size="sm" variant="ghost" onClick={() => setPrimaryOpen(true)}><Star className="size-3.5" />Make primary</Button>
        )}
        {admin && <button onClick={() => setEraseOpen(true)} className="ml-auto text-[12px] text-faint hover:text-red-600">Erase personal data</button>}
      </div>
      {find.data?.note && <p className="mt-2 text-[12px] text-muted">{find.data.note}</p>}
      {find.error && <p className="mt-2 text-[12px] text-red-600">{find.error.message}</p>}
      {open && (
        <div className="mt-3 grid gap-3 rounded-lg bg-black/[0.02] p-3 md:grid-cols-2">
          <ul className="space-y-1.5">
            {c.score_breakdown.map((r) => (
              <li key={r.key} className="flex items-start justify-between gap-3 text-[12px]">
                <span><span className="font-medium text-ink-2">{r.label}</span> <span className="text-muted">— {r.reason}</span></span>
                <span className="tabular shrink-0 text-ink">{r.score} / {r.max}</span>
              </li>
            ))}
          </ul>
          <ul className="space-y-2">
            {c.sources.map((s, i) => (
              <li key={i} className="text-[12px]">
                <blockquote className="border-l-2 border-amber-200 pl-2 text-ink-2">“{s.excerpt}”</blockquote>
                <p className="mt-0.5 text-faint">
                  {s.url ? <a href={s.url} target="_blank" rel="noopener noreferrer" className="hover:text-ink">{hostOf(s.url)}</a> : "source"}
                  {" · "}{s.category.replace(/_/g, " ")} · reliability {s.reliability.toFixed(2)}
                  {s.published_at ? ` · published ${formatDate(s.published_at)}` : ""} · retrieved {formatDate(s.retrieved_at)}
                </p>
              </li>
            ))}
          </ul>
          {c.email_checked_at && <p className="text-[12px] text-muted md:col-span-2">Email: {c.email_status_help}{c.email_source ? ` (via ${c.email_source})` : ""}, checked {formatDate(c.email_checked_at)}.</p>}
        </div>
      )}
      <Dialog open={primaryOpen} onOpenChange={setPrimaryOpen} title={`Make ${c.full_name} the primary contact`}
        description="Your reason is recorded in the audit trail. The previous primary becomes an alternative.">
        <Field label="Reason" htmlFor={`reason-${c.id}`}>
          <Textarea id={`reason-${c.id}`} value={reason} onChange={(e) => setReason(e.target.value)} rows={3} placeholder="e.g. Owns the SOC 2 programme according to the trust page" />
        </Field>
        {makePrimary.error && <p className="mt-2 text-[12px] text-red-600">{makePrimary.error.message}</p>}
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setPrimaryOpen(false)}>Cancel</Button>
          <Button onClick={() => makePrimary.mutate()} loading={makePrimary.isPending} disabled={reason.trim().length < 3}>Make primary</Button>
        </div>
      </Dialog>
      <Dialog open={eraseOpen} onOpenChange={setEraseOpen} title={`Erase ${c.full_name}`}
        description="For a request to be forgotten. Their name, address, profile and sources are removed from this contact and from every draft, email, reply, meeting and pending CRM update about them. Their address stays on the suppression list so they are never emailed again. This cannot be undone.">
        <div className="space-y-3">
          <Field label="Reason (kept in the audit trail, without their details)" htmlFor={`erase-reason-${c.id}`}>
            <Textarea id={`erase-reason-${c.id}`} value={eraseReason} onChange={(e) => setEraseReason(e.target.value)} rows={2} placeholder="e.g. Asked by email to delete their data" />
          </Field>
          <Field label={`Type “${c.full_name}” to confirm`} htmlFor={`erase-name-${c.id}`}>
            <Input id={`erase-name-${c.id}`} value={confirmName} onChange={(e) => setConfirmName(e.target.value)} autoComplete="off" />
          </Field>
          {erase.error && <p className="text-[12px] text-red-600" role="alert">{erase.error.message}</p>}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setEraseOpen(false)}>Cancel</Button>
            <Button variant="danger" onClick={() => erase.mutate()} loading={erase.isPending}
              disabled={eraseReason.trim().length < 5 || confirmName.trim().toLowerCase() !== c.full_name.trim().toLowerCase()}>Erase</Button>
          </div>
        </div>
      </Dialog>
    </li>
  );
}

export function IntentCard({ a }: { a: IntentAssessment }) {
  const m = bandMeta[a.band];
  const top = a.signals.find((s) => s.key === a.top_trigger);
  return (
    <div>
      <div className="flex items-center justify-between gap-2">
        <span className="tabular font-display text-[40px] leading-none text-ink">{a.score.toFixed(0)}<span className="ml-1 font-sans text-[13px] text-faint">/ 100</span></span>
        <Badge tone={m.tone} dot>{m.label}</Badge>
      </div>
      <p className="mt-3 text-[12px] leading-relaxed text-muted">
        Signals cover <span className="tabular font-medium text-ink-2">{Math.round(a.coverage * 100)}%</span> of the rubric; unknown signals are not counted as zero.
        {top && <> Strongest trigger: <span className="font-medium text-ink-2">{top.label}</span>.</>} Intent orders the queue and never changes the ICP decision.
      </p>
    </div>
  );
}
