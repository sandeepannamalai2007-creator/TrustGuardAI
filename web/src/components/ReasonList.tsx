import { describeReason } from "@/lib/format";

/** The verifier's explanations, as plain sentences with the numbers behind them. */
export function ReasonList({ reasons, empty = "No explanation recorded for the latest window." }: { reasons: string[]; empty?: string }) {
  if (reasons.length === 0) return <p className="m-0 text-[13px] text-fg-muted">{empty}</p>;
  return (
    <ul className="m-0 flex flex-col gap-2 pl-[18px] leading-relaxed text-[#c9cfda]">
      {reasons.map((raw, i) => {
        const r = describeReason(raw);
        return (
          <li key={i}>
            {r.text}
            {r.spread !== undefined && (
              <span className="text-fg-muted"> That is {r.spread.toFixed(1)}× this student's usual variation.</span>
            )}
          </li>
        );
      })}
    </ul>
  );
}
