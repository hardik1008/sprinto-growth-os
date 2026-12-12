import { Repeat } from "lucide-react";
import { StagePage } from "@/components/features/stage-page";

export default function Page() {
  return (
    <StagePage eyebrow="Agent 13" title="Follow-ups" icon={<Repeat />} emptyTitle="No follow-ups scheduled"
      description="Scheduled follow-ups awaiting your approval, with automatic cancellation when a prospect replies, books, opts out or bounces."
      requires={[
        "Default cadence: +3 business days without a reply, then +7 business days (configurable)",
        "Thread is re-checked immediately before every send",
        "Follow-ups require human approval",
      ]}>
      Follow-ups are created only for emails that were actually sent and have had no reply.
    </StagePage>
  );
}
