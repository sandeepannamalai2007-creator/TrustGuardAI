import type { Overview, SecurityState } from "@/lib/api";
import { STATE_LABEL } from "@/lib/format";

const COLOR: Record<SecurityState, string> = {
  NORMAL: "#43D18A",
  SUSPICIOUS: "#F2B33D",
  HIGH_RISK: "#FF8A4C",
  LOCKED: "#FF6B6B",
};
const ORDER: SecurityState[] = ["NORMAL", "SUSPICIOUS", "HIGH_RISK", "LOCKED"];

export function StateBreakdown({ overview }: { overview: Overview }) {
  const total = ORDER.reduce((n, s) => n + overview.states[s], 0);
  const summary = ORDER.map((s) => `${overview.states[s]} ${STATE_LABEL[s].toLowerCase()}`).join(", ");
  return (
    <div className="flex flex-col gap-4">
      <div role="img" aria-label={total ? summary : "No active sessions"} className="flex h-2.5 gap-0.5 overflow-hidden rounded-full bg-raised">
        {ORDER.filter((s) => overview.states[s] > 0).map((s) => (
          <span key={s} style={{ flex: overview.states[s], background: COLOR[s] }} />
        ))}
      </div>
      <ul className="m-0 flex list-none flex-col gap-2.5 p-0 text-[13px]">
        {ORDER.map((s) => (
          <li key={s} className="flex items-center gap-2.5">
            <span className="size-2 rounded-sm" style={{ background: COLOR[s] }} aria-hidden="true" />
            {STATE_LABEL[s]}
            <span className="ml-auto tabular-nums">{overview.states[s]}</span>
          </li>
        ))}
        <li className="flex items-center gap-2.5 text-fg-muted">
          <span className="size-2 rounded-sm bg-signal" aria-hidden="true" />
          Still enrolling
          <span className="ml-auto tabular-nums">{overview.enrolling}</span>
        </li>
      </ul>
      <p className="m-0 text-xs leading-relaxed text-fg-muted">
        A session moves up one state after a run of low-trust windows and back down after good ones. Locked sessions also lock the
        account until an admin unlocks it.
      </p>
    </div>
  );
}
