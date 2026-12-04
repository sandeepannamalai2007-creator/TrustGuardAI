import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { CartesianGrid, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge } from "@/components/ui/badge";
import { Card, CardBody, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api, type Behavior as BehaviorData, type BehaviorFeature } from "@/lib/api";
import { clockTime, STATE_LABEL } from "@/lib/format";
import { usePoll } from "@/lib/usePoll";

const FEATURES: { key: BehaviorFeature; label: string; unit: string; digits: number; higher: string; lower: string }[] = [
  { key: "avg_dwell_time_ms", label: "Hold time per key", unit: "ms", digits: 0, higher: "holding keys longer", lower: "releasing keys faster" },
  { key: "avg_flight_time_ms", label: "Gap between keys", unit: "ms", digits: 0, higher: "leaving longer gaps", lower: "leaving shorter gaps" },
  { key: "typing_speed_cps", label: "Typing speed", unit: "keys/s", digits: 1, higher: "typing faster", lower: "typing slower" },
];
const DRIFT_LIMIT = 2; // spreads from baseline that count as a clear change

/** How far a value is from the baseline, in the student's usual spreads. */
export function spreads(value: number | null, base?: { mean: number; spread: number }): number | null {
  if (value === null || !base || base.spread <= 0) return null;
  return (value - base.mean) / base.spread;
}

export function Behavior() {
  const [params, setParams] = useSearchParams();
  const sessions = usePoll((signal) => api.sessions(false, signal), 15_000);
  const chosen = params.get("session") ?? sessions.data?.find((s) => s.active && !s.enrolling)?.session_id ?? sessions.data?.[0]?.session_id ?? null;
  const behavior = usePoll((signal) => (chosen ? api.behavior(chosen, signal) : Promise.resolve(undefined)), 5000, [chosen]);

  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-wrap items-end gap-4">
        <div className="mr-auto flex flex-col gap-1.5">
          <h1 className="text-2xl font-semibold tracking-tight">Behavior</h1>
          <p className="text-fg-muted">How one student's typing compares with their own enrolled profile, window by window</p>
        </div>
        <label className="flex flex-col gap-1 text-xs text-fg-muted">
          Session
          <select
            value={chosen ?? ""}
            onChange={(e) => setParams({ session: e.target.value })}
            disabled={!sessions.data?.length}
            className="h-9 min-w-72 rounded-control border border-line-strong bg-surface px-2.5 text-[13px] text-fg"
          >
            {(sessions.data ?? []).map((s) => (
              <option key={s.session_id} value={s.session_id ?? ""}>
                {s.name === s.user_id ? s.user_id : `${s.name}, ${s.user_id}`}, {s.started_at ? clockTime(s.started_at, false) : ""}
                {s.active ? `, ${STATE_LABEL[s.security_state]}` : ", ended"}
              </option>
            ))}
          </select>
        </label>
      </header>

      {(sessions.error || behavior.error) && (
        <p role="alert" className="m-0 rounded-panel border border-[#5a2a2e] bg-locked-bg px-4 py-3 text-[13px] text-[#ffb4b4]">
          {(sessions.error ?? behavior.error)!.message}
        </p>
      )}

      {sessions.loading || (chosen && !behavior.data && !behavior.error) ? (
        <Skeleton className="h-[520px] rounded-panel" />
      ) : !chosen ? (
        <Empty title="No sessions yet" body="Behavior appears once a student signs in and types." />
      ) : behavior.data ? (
        <BehaviorView data={behavior.data} />
      ) : null}
    </div>
  );
}

function BehaviorView({ data }: { data: BehaviorData }) {
  const latest = data.windows.at(-1);
  const summary = useMemo(() => {
    if (!latest) return null;
    const changed = FEATURES.map((f) => ({ f, z: spreads(latest[f.key], data.baseline[f.key]) })).filter(
      (x): x is { f: (typeof FEATURES)[number]; z: number } => x.z !== null && Math.abs(x.z) >= DRIFT_LIMIT,
    );
    if (changed.length === 0) return "In the latest window, all three features are within 2 of this student's usual spreads from their baseline.";
    return `In the latest window this student is ${changed.map(({ f, z }) => `${z > 0 ? f.higher : f.lower} (${Math.abs(z).toFixed(1)} spreads)`).join(", ")}.`;
  }, [latest, data.baseline]);

  if (data.enrollment_status !== "COMPLETE") {
    return <Empty title="Baseline not complete" body={`${data.name} is still enrolling. Comparisons start once 5 baseline windows are collected.`} />;
  }
  if (data.windows.length === 0) {
    return <Empty title="No scored windows yet" body="Charts fill in as this student keeps typing." />;
  }

  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>Drift from profile, per scored window</CardTitle>
          <span className="flex items-center gap-2 text-xs text-fg-muted">
            Lower
            <span className="h-2 w-28 rounded-full" style={{ background: "linear-gradient(90deg,#6E9BFF,#1B2030,#FF8A4C)" }} aria-hidden="true" />
            Higher
          </span>
        </CardHeader>
        <CardBody className="flex flex-col gap-3">
          <DriftGrid data={data} />
          <p className="m-0 text-[13px] leading-relaxed text-[#c9cfda]">{summary}</p>
        </CardBody>
      </Card>

      <div className="grid gap-3 [grid-template-columns:repeat(auto-fit,minmax(340px,1fr))]">
        {FEATURES.map((f) => (
          <FeatureChart key={f.key} data={data} feature={f} />
        ))}
        <Card>
          <CardHeader className="flex-col items-start gap-1.5">
            <CardTitle>Mouse speed</CardTitle>
            <Badge tone="neutral" className="border border-line-strong bg-transparent text-fg-muted">
              Not used in scoring
            </Badge>
          </CardHeader>
          <CardBody className="flex flex-col gap-2">
            {data.windows.some((w) => (w.mouse_velocity_px_s ?? 0) > 0) ? (
              <SeriesChart rows={data.windows.map((w) => ({ t: clockTime(w.timestamp), v: w.mouse_velocity_px_s }))} color="#7D8797" unit="px/s" />
            ) : (
              <p className="m-0 flex h-40 items-center justify-center rounded-control border border-dashed border-line-strong text-[13px] text-fg-muted">
                No mouse movement recorded in this session.
              </p>
            )}
            <p className="m-0 text-xs leading-relaxed text-fg-muted">
              Recorded for context only. The public benchmark has no mouse data, so its accuracy is unmeasured.
            </p>
          </CardBody>
        </Card>
      </div>
      <p className="m-0 text-xs leading-relaxed text-fg-subtle">
        Baseline from {data.baseline_windows} enrolled windows. Raw key timings are never stored, so these are the three features kept per
        window; the verifier scores all seven. A band is the student's mean plus or minus one usual spread.
      </p>
    </>
  );
}

function DriftGrid({ data }: { data: BehaviorData }) {
  const windows = data.windows.slice(-36);
  const color = (z: number | null) => {
    if (z === null) return "#1B2030";
    const t = Math.min(Math.abs(z) / 3, 1);
    const [r, g, b] = z >= 0 ? [255, 138, 76] : [110, 155, 255];
    const mix = (c: number, base: number) => Math.round(base + (c - base) * t);
    return `rgb(${mix(r, 27)},${mix(g, 32)},${mix(b, 48)})`;
  };
  return (
    <div className="overflow-x-auto">
      <table className="border-separate border-spacing-[3px] text-xs">
        <caption className="sr-only">Distance from baseline in usual spreads, per window</caption>
        <tbody>
          {FEATURES.map((f) => (
            <tr key={f.key}>
              <th scope="row" className="pr-3 text-left font-normal whitespace-nowrap text-fg-muted">
                {f.label}
              </th>
              {windows.map((w, i) => {
                const z = spreads(w[f.key], data.baseline[f.key]);
                return (
                  <td
                    key={i}
                    title={`${clockTime(w.timestamp)}: ${z === null ? "no data" : `${z > 0 ? "+" : ""}${z.toFixed(1)} spreads`}`}
                    className="h-6 w-6 min-w-6 rounded-[3px]"
                    style={{ background: color(z) }}
                  >
                    <span className="sr-only">{z === null ? "no data" : z.toFixed(1)}</span>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function FeatureChart({ data, feature: f }: { data: BehaviorData; feature: (typeof FEATURES)[number] }) {
  const base = data.baseline[f.key];
  const last = data.windows.at(-1)?.[f.key] ?? null;
  const fmt = (v: number) => `${v.toFixed(f.digits)} ${f.unit}`;
  return (
    <Card>
      <CardHeader className="flex-col items-start gap-1">
        <CardTitle>{f.label}</CardTitle>
        {base && last !== null && (
          <span className="text-[13px] text-fg-muted">
            {fmt(base.mean)} baseline, {fmt(last)} now
          </span>
        )}
      </CardHeader>
      <CardBody>
        <SeriesChart rows={data.windows.map((w) => ({ t: clockTime(w.timestamp), v: w[f.key] }))} color="#F2B33D" unit={f.unit} band={base} digits={f.digits} />
      </CardBody>
    </Card>
  );
}

function SeriesChart({
  rows,
  color,
  unit,
  band,
  digits = 0,
}: {
  rows: { t: string; v: number | null }[];
  color: string;
  unit: string;
  band?: { mean: number; spread: number };
  digits?: number;
}) {
  const values = rows.map((r) => r.v).filter((v): v is number => v !== null);
  const lo = Math.min(...values, band ? band.mean - band.spread : Infinity);
  const hi = Math.max(...values, band ? band.mean + band.spread : -Infinity);
  const pad = (hi - lo) * 0.15 || 1;
  return (
    <div className="h-40" role="img" aria-label={`${values.length} windows${band ? `, baseline ${band.mean.toFixed(digits)} ${unit}` : ""}, latest ${values.at(-1)?.toFixed(digits) ?? "none"} ${unit}`}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={rows} margin={{ top: 6, right: 6, bottom: 0, left: -8 }}>
          <CartesianGrid stroke="#222835" vertical={false} />
          <XAxis dataKey="t" tick={{ fill: "#7D8797", fontSize: 11 }} tickMargin={8} tickLine={false} axisLine={false} minTickGap={40} />
          <YAxis
            domain={[Math.max(0, lo - pad), hi + pad]}
            tickFormatter={(v: number) => v.toFixed(digits)}
            tick={{ fill: "#7D8797", fontSize: 11 }}
            tickLine={false}
            axisLine={false}
            width={44}
          />
          <Tooltip
            contentStyle={{ background: "#1B2030", border: "1px solid #313849", borderRadius: 8, fontSize: 12 }}
            labelStyle={{ color: "#A3ACBB" }}
            formatter={(v) => [`${Number(v).toFixed(digits)} ${unit}`, "This window"]}
          />
          {band && <ReferenceArea y1={band.mean - band.spread} y2={band.mean + band.spread} fill="#6E9BFF" fillOpacity={0.12} stroke="none" />}
          {band && <ReferenceLine y={band.mean} stroke="#6E9BFF" strokeDasharray="4 4" />}
          <Line type="linear" dataKey="v" stroke={color} strokeWidth={2} dot={rows.length < 25 ? { r: 2.5, fill: color } : false} connectNulls isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

function Empty({ title, body }: { title: string; body: string }) {
  return (
    <Card className="flex flex-col items-center gap-1.5 px-6 py-16 text-center">
      <p className="m-0 text-base font-semibold">{title}</p>
      <p className="m-0 max-w-md text-[13px] leading-relaxed text-fg-muted">{body}</p>
    </Card>
  );
}
