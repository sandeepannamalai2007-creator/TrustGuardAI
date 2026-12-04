import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { clockTime } from "@/lib/format";

interface Props {
  points: { timestamp: string; trust_score: number }[];
  threshold: number;
  height?: number;
}

/** One session's trust score per window, with the accept threshold. */
export function TrustHistoryChart({ points, threshold, height = 160 }: Props) {
  if (points.length === 0) {
    return (
      <p className="flex items-center justify-center rounded-control border border-dashed border-line-strong text-[13px] text-fg-muted" style={{ height }}>
        No scored windows yet. Scoring starts after enrollment.
      </p>
    );
  }
  const data = points.map((p) => ({ t: clockTime(p.timestamp), trust: Math.round(p.trust_score * 10) / 10 }));
  const below = points.filter((p) => p.trust_score < threshold).length;
  const last = points[points.length - 1].trust_score;
  return (
    <div
      style={{ height }}
      role="img"
      aria-label={`${points.length} scored windows, ${below} below the threshold of ${threshold}. Latest trust ${Math.round(last)}.`}
    >
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 6, right: 6, bottom: 0, left: -22 }}>
          <CartesianGrid stroke="#222835" vertical={false} />
          <XAxis dataKey="t" tick={{ fill: "#7D8797", fontSize: 11 }} tickMargin={8} tickLine={false} axisLine={false} minTickGap={40} />
          <YAxis domain={[0, 100]} ticks={[0, 50, 100]} tick={{ fill: "#7D8797", fontSize: 11 }} tickLine={false} axisLine={false} />
          <Tooltip
            cursor={{ stroke: "#313849" }}
            contentStyle={{ background: "#1B2030", border: "1px solid #313849", borderRadius: 8, fontSize: 12 }}
            labelStyle={{ color: "#A3ACBB" }}
            formatter={(v) => [v, "Trust"]}
          />
          <ReferenceLine y={threshold} stroke="#FF6B6B" strokeDasharray="5 5" strokeWidth={1.5} />
          <Line type="linear" dataKey="trust" stroke="#6E9BFF" strokeWidth={2.2} dot={points.length < 25 ? { r: 2.5, fill: "#6E9BFF" } : false} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
