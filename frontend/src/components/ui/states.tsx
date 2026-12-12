"use client";

import type { ReactNode } from "react";
import { motion } from "framer-motion";
import { AlertTriangle } from "lucide-react";
import { cn } from "@/lib/format";
import { ApiError } from "@/lib/api";

export function EmptyState({ icon, title, children, action, className, note }: {
  icon: ReactNode; title: string; children?: ReactNode; action?: ReactNode; className?: string; note?: ReactNode;
}) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, ease: [0.2, 0.7, 0.2, 1] }}
      className={cn("flex flex-col items-center px-6 py-16 text-center", className)}
    >
      <div className="relative mb-5">
        <div className="absolute inset-0 -m-3 rounded-full bg-amber-50 blur-md" aria-hidden />
        <div className="relative grid size-12 place-items-center rounded-2xl border border-line bg-surface text-amber-600 shadow-card [&_svg]:size-5">
          {icon}
        </div>
      </div>
      <h3 className="font-display text-xl tracking-[-0.01em] text-ink">{title}</h3>
      {children && <div className="mt-2 max-w-md text-[14px] leading-relaxed text-muted">{children}</div>}
      {action && <div className="mt-6 flex flex-wrap justify-center gap-2">{action}</div>}
      {note && <div className="mt-6 max-w-md text-[12px] text-faint">{note}</div>}
    </motion.div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = error instanceof Error ? error.message : "Unknown error";
  const status = error instanceof ApiError ? error.status : undefined;
  return (
    <div className="flex items-start gap-3 rounded-xl border border-red-100 bg-red-50 px-4 py-3 text-sm text-red-600" role="alert">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" />
      <div className="flex-1">
        <p className="font-medium">Could not load this data{status ? ` (HTTP ${status})` : ""}</p>
        <p className="mt-0.5 text-red-600/80">{message}</p>
      </div>
      {onRetry && <button onClick={onRetry} className="text-[13px] font-medium underline underline-offset-2">Retry</button>}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("animate-pulse rounded-md bg-black/[0.05]", className)} />;
}

export function TableSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div className="divide-y divide-line">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="flex items-center gap-4 px-5 py-4">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="h-4 w-24" />
          <Skeleton className="ml-auto h-4 w-16" />
        </div>
      ))}
    </div>
  );
}
