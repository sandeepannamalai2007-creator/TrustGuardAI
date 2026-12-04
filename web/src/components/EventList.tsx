import type { DashboardEvent } from "@/lib/api";
import { actionLabel, actionTone, clockTime } from "@/lib/format";
import { Badge } from "./ui/badge";

function shortTarget(target: string) {
  return /^[0-9a-f-]{36}$/i.test(target) ? target.slice(0, 8) : target;
}

export function EventList({ events }: { events: DashboardEvent[] }) {
  if (events.length === 0) {
    return <p className="px-5 pb-5 text-[13px] text-fg-muted">Nothing has happened yet. Events appear here as students sign in and type.</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[600px] border-collapse text-[13px]">
        <thead className="sr-only">
          <tr>
            <th>Time</th>
            <th>Event</th>
            <th>Detail</th>
            <th>Target</th>
          </tr>
        </thead>
        <tbody>
          {events.map((e) => (
            <tr key={e.id} className="border-t border-hairline hover:bg-[#181d28]">
              <td className="w-20 py-2.5 pl-5 tabular-nums text-fg-subtle">{clockTime(e.timestamp)}</td>
              <td className="w-36 py-2.5">
                <Badge tone={actionTone(e.action, e.result)}>{actionLabel(e.action, e.result)}</Badge>
              </td>
              <td className="py-2.5 pr-3">
                <span className="font-medium">{e.actor}</span>
                {e.details && <span className="text-fg-muted">: {e.details}</span>}
              </td>
              <td className="w-24 py-2.5 pr-5 font-mono text-xs text-fg-muted">{shortTarget(e.target)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
