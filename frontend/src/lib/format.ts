export function cn(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

const dtf = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" });
const df = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium" });

export function formatDateTime(iso: string | null | undefined): string {
  return iso ? dtf.format(new Date(iso)) : "—";
}

export function formatDate(iso: string | null | undefined): string {
  return iso ? df.format(new Date(iso)) : "—";
}

export function relativeTime(iso: string): string {
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  if (diff < 86400 * 7) return `${Math.floor(diff / 86400)} d ago`;
  return formatDate(iso);
}

const ACRONYMS: Record<string, string> = { llm: "LLM", crm: "CRM", icp: "ICP" };

export function plural(n: number, word: string, pluralWord = `${word}s`): string {
  return `${n} ${n === 1 ? word : pluralWord}`;
}

export function humanize(value: string): string {
  if (ACRONYMS[value]) return ACRONYMS[value];
  return value.replace(/[._]/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}
