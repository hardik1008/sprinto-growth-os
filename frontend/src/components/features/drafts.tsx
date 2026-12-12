import type { Tone } from "@/components/ui/badge";
import type { DraftStatus } from "@/lib/types";

export const draftStatusMeta: Record<DraftStatus, { tone: Tone; label: string }> = {
  generating: { tone: "blue", label: "Drafting" },
  needs_review: { tone: "amber", label: "Needs review" },
  approved: { tone: "green", label: "Approved" },
  rejected: { tone: "neutral", label: "Rejected" },
  sending: { tone: "blue", label: "Sending" },
  sent: { tone: "green", label: "Sent" },
  send_failed: { tone: "red", label: "Send failed" },
  cancelled: { tone: "neutral", label: "Cancelled" },
  failed: { tone: "red", label: "Drafting failed" },
};
