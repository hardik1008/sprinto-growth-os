import { Bot, Cog, User } from "lucide-react";
import type { AuditEntry } from "@/lib/types";
import { humanize, relativeTime } from "@/lib/format";

const ACTION_TEXT: Record<string, (e: AuditEntry) => string> = {
  "campaign.created": (e) => `imported campaign “${String(e.after?.name ?? "")}” — ${e.after?.accepted ?? 0} companies`,
  "campaign.status_changed": (e) => `changed campaign status to ${String(e.after?.status ?? "")}`,
  "integration.configured": (e) => `saved ${String(e.after?.provider ?? "")} credentials`,
  "integration.tested": (e) => `tested ${String(e.after?.provider ?? "")}: ${e.after?.ok ? "connected" : "failed"}`,
  "integration.removed": (e) => `removed ${String(e.before?.provider ?? "")}`,
  "auth.login": () => "signed in",
  "auth.registered": () => "created an account",
  "workspace.created": (e) => `created workspace “${String(e.after?.name ?? "")}”`,
  "workspace.updated": () => "updated workspace settings",
  "member.added": (e) => `added ${String(e.after?.email ?? "")} as ${humanize(String(e.after?.role ?? ""))}`,
  "member.role_changed": (e) => `changed a member's role to ${humanize(String(e.after?.role ?? ""))}`,
  "suppression.added": (e) => `suppressed ${String(e.after?.email ?? e.after?.domain ?? "")}`,
  "suppression.removed": (e) => `removed suppression for ${String(e.before?.email ?? e.before?.domain ?? "")}`,
};

export function describeAudit(e: AuditEntry): string {
  return ACTION_TEXT[e.action]?.(e) ?? humanize(e.action);
}

export function ActorIcon({ type }: { type: AuditEntry["actor_type"] }) {
  const Icon = type === "agent" ? Bot : type === "system" ? Cog : User;
  return (
    <div className="grid size-7 shrink-0 place-items-center rounded-full border border-line bg-canvas text-muted">
      <Icon className="size-3.5" />
    </div>
  );
}

export function ActivityFeed({ items }: { items: AuditEntry[] }) {
  return (
    <ul className="divide-y divide-line">
      {items.map((e) => (
        <li key={e.id} className="flex items-start gap-3 px-5 py-3">
          <ActorIcon type={e.actor_type} />
          <p className="min-w-0 flex-1 text-[13px] leading-snug text-ink-2">
            <span className="font-medium text-ink">{e.actor?.full_name ?? humanize(e.actor_type)}</span> {describeAudit(e)}
          </p>
          <time className="shrink-0 text-[12px] text-faint" dateTime={e.created_at}>{relativeTime(e.created_at)}</time>
        </li>
      ))}
    </ul>
  );
}
