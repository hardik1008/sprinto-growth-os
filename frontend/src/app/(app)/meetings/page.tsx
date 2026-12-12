import { CalendarClock } from "lucide-react";
import { StagePage } from "@/components/features/stage-page";

export default function Page() {
  return (
    <StagePage eyebrow="Agent 14" title="Meetings" icon={<CalendarClock />} emptyTitle="0 meetings booked"
      description="30-minute introductory calls booked from real calendar availability."
      requires={[
        "Requires a connected Google Calendar",
        "Monday–Friday, 10:00–18:00 Asia/Kolkata, no back-to-back meetings",
        "Availability is re-checked immediately before an event is created",
      ]}>
      No meetings have been booked in this workspace.
    </StagePage>
  );
}
