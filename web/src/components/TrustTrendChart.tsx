import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { TrendBucket } from "@/lib/api";
import { clockTime, parseUtc } from "@/lib/format";

interface Props {
  buckets: TrendBucket[];
  threshold: number;
  windowMinutes: number;
}

function label(ts: string, windowMinutes: number) {
  const d = parseUtc(ts);
  if (windowMinutes > 1440) return d.toLocaleDateString([], { weekday: "short", day: "numeric" });
  return clockTime(d, false);
}

/** Average and lowest trust per time bucket, with the accept threshold as a dashed line. */
export function TrustTrendChart({ buckets, threshold, windowMinutes }: Props) {
  const data = buckets.map((b) => ({ t: label(b.start, windowMinutes), average: b.average, lowest: b.lowest, windows: b.windows }));
  const scored = buckets.reduce((n, b) => n + b.windows, 0);

  if (scored === 0) {
    return (
      <div className="flex h-56 flex-col items-center justify-center gap-1 rounded-control border border-dashed border-line-strong text-center">
        <p className="font-medium">No scored typing in this period</p>
        <p className="text-[13px] text-fg-muted">The chart fills in once a student has enrolled and keeps typing.</p>
      </div>
    );
  }

  const lows = buckets.filter((b) => b.lowest !== null && b.lowest < threshold).length;
  return (
    <figure className="m-0">
      <div
        className="h-56"
        role="img"
        aria-label={`Trust over time from ${scored} scored windows. The lowest session fell below the threshold of ${threshold} in ${lows} of ${buckets.length} periods.`}
      >
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 6, right: 8, bottom: 0, left: -18 }}>
            <CartesianGrid stroke="#222835" vertical={false} />
            <XAxis dataKey="t" tick={{ fill: "#7D8797", fontSize: 11 }} tickMargin={8} tickLine={false} axisLine={false} interval="preserveStartEnd" minTickGap={24} />
            <YAxis domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tick={{ fill: "#7D8797", fontSize: 11 }} tickLine={false} axisLine={false} />
            <Tooltip
              cursor={{ stroke: "#313849" }}
              contentStyle={{ background: "#1B2030", border: "1px solid #313849", borderRadius: 8, fontSize: 12 }}
              labelStyle={{ color: "#A3ACBB" }}
              formatter={(v, name) => [v ?? "No data", name === "average" ? "Average" : "Lowest session"]}
            />
            <ReferenceLine y={threshold} stroke="#FF6B6B" strokeDasharray="5 5" strokeWidth={1.5} />
            <Line type="monotone" dataKey="lowest" stroke="#F2B33D" strokeWidth={1.8} dot={false} connectNulls isAnimationActive={false} />
            <Line type="monotone" dataKey="average" stroke="#6E9BFF" strokeWidth={2.2} dot={false} connectNulls isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}
