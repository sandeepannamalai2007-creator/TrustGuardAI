import type { DashboardEvent } from "@/lib/api";
import { actionLabel, clockTime } from "@/lib/format";

export function EventTimeline({ events }: { events: DashboardEvent[] }) {
  if (events.length === 0) return <p className="m-0 text-[13px] text-fg-muted">No security events for this session yet.</p>;
  return (
    <ol className="m-0 flex list-none flex-col gap-2.5 p-0 text-[13px]">
      {events.slice(0, 8).map((e) => (
        <li key={e.id} className="flex gap-3">
          <span className="w-16 shrink-0 tabular-nums text-fg-subtle">{clockTime(e.timestamp, false)}</span>
          <span>
            <span className="font-medium">{actionLabel(e.action, e.result)}</span>
            {e.details && <span className="text-fg-muted">: {e.details}</span>}
          </span>
        </li>
      ))}
    </ol>
  );
}
