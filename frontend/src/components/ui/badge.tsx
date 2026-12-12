import type { ReactNode } from "react";
import { cn } from "@/lib/format";

export type Tone = "neutral" | "amber" | "green" | "red" | "blue";
const tones: Record<Tone, string> = {
  neutral: "bg-black/[0.04] text-ink-2 ring-line",
  amber: "bg-amber-50 text-amber-700 ring-amber-100",
  green: "bg-green-50 text-green-700 ring-green-100",
  red: "bg-red-50 text-red-600 ring-red-100",
  blue: "bg-blue-50 text-blue-600 ring-blue-50",
};

export function Badge({ tone = "neutral", children, dot, className }: {
  tone?: Tone; children: ReactNode; dot?: boolean; className?: string;
}) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[12px] font-medium ring-1 ring-inset whitespace-nowrap", tones[tone], className)}>
      {dot && <span className="size-1.5 rounded-full bg-current opacity-80" />}
      {children}
    </span>
  );
}
