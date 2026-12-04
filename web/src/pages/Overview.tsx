import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { EventList } from "@/components/EventList";
import { Kpi } from "@/components/Kpi";
import { StateBreakdown } from "@/components/StateBreakdown";
import { TrustTrendChart } from "@/components/TrustTrendChart";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { secondsAgo } from "@/lib/format";
import { usePoll } from "@/lib/usePoll";

const RANGES = [
  { minutes: 60, label: "Last hour" },
  { minutes: 1440, label: "24 hours" },
  { minutes: 10080, label: "7 days" },
];

export const REFRESH_MS = 5000;

export function Overview() {
  const [range, setRange] = useState(60);
  const { data, error, loading, updatedAt, refresh } = usePoll((signal) => api.overview(range, signal), REFRESH_MS, [range]);

  const review = data ? data.states.SUSPICIOUS + data.states.HIGH_RISK + data.states.LOCKED : 0;
  const stepUps = data ? data.step_ups_passed + data.step_ups_failed : 0;

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-wrap items-end gap-4">
        <div className="mr-auto flex flex-col gap-1.5">
          <h1 className="text-2xl font-semibold tracking-tight">Overview</h1>
          <p className="text-fg-muted">Live state of every monitored session</p>
        </div>
        <span className="flex items-center gap-1.5 text-[13px] text-fg-muted" aria-live="polite">
          <span className={cn("size-[7px] rounded-full", error ? "bg-locked" : "bg-normal")} aria-hidden="true" />
          {error ? "Not updating" : updatedAt ? `Updated ${secondsAgo(updatedAt)}` : "Loading"}
        </span>
        <div role="group" aria-label="Time range" className="flex rounded-control border border-line bg-surface p-[3px]">
          {RANGES.map((r) => (
            <button
              key={r.minutes}
              type="button"
              aria-pressed={range === r.minutes}
              onClick={() => setRange(r.minutes)}
              className={cn(
                "h-[30px] rounded-[6px] px-3 text-[13px]",
                range === r.minutes ? "bg-[#252c3d] font-medium text-fg" : "text-fg-muted hover:text-fg",
              )}
            >
              {r.label}
            </button>
          ))}
        </div>
        <Button onClick={refresh} aria-label="Refresh now">
          <RefreshCw size={15} aria-hidden="true" />
          Refresh
        </Button>
      </header>

      {error && (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-panel border border-[#5a2a2e] bg-locked-bg px-4 py-3 text-[13px] text-[#ffb4b4]">
          <span className="mr-auto">
            {error.message}
            {data && " Showing the last figures received."}
          </span>
          <Button size="sm" variant="danger" onClick={refresh}>
            Try again
          </Button>
        </div>
      )}

      <section aria-label="Key figures" className="grid gap-3 [grid-template-columns:repeat(auto-fit,minmax(220px,1fr))]">
        {loading || !data ? (
          [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[118px] rounded-panel" />)
        ) : (
          <>
            <Kpi
              label="Active sessions"
              value={data.active_sessions}
              note={data.enrolling ? `${data.enrolling} still enrolling` : "Sessions that sent typing in the last 2 min"}
            />
            <Kpi
              label="Average trust score"
              value={data.average_trust ?? "–"}
              note={`Accept threshold is ${data.accept_threshold}`}
            />
            <Kpi
              label="Needs review"
              value={review}
              to="/threats"
              attention={review > 0}
              note={
                review > 0
                  ? `${data.states.SUSPICIOUS} suspicious, ${data.states.HIGH_RISK} high risk, ${data.states.LOCKED} locked`
                  : data.locked_accounts
                    ? `${data.locked_accounts} locked account${data.locked_accounts > 1 ? "s" : ""} waiting for review`
                    : "No flagged sessions"
              }
            />
            <Kpi
              label="Step-up pass rate"
              value={stepUps ? `${Math.round((100 * data.step_ups_passed) / stepUps)}%` : "–"}
              note={stepUps ? `${data.step_ups_passed} of ${stepUps} passed` : "No step-ups in this period"}
            />
          </>
        )}
      </section>

      <div className="grid gap-3 [grid-template-columns:repeat(auto-fit,minmax(320px,1fr))]">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Trust score, all sessions</CardTitle>
            <Legend color="#6E9BFF" label="Average" />
            <Legend color="#F2B33D" label="Lowest session" />
            <Legend color="#FF6B6B" label={`Threshold ${data?.accept_threshold ?? 50}`} dashed />
          </CardHeader>
          <CardBody>
            {loading || !data ? (
              <Skeleton className="h-56" />
            ) : (
              <TrustTrendChart buckets={data.trust_trend} threshold={data.accept_threshold} windowMinutes={data.window_minutes} />
            )}
          </CardBody>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Session states</CardTitle>
          </CardHeader>
          <CardBody>{loading || !data ? <Skeleton className="h-40" /> : <StateBreakdown overview={data} />}</CardBody>
        </Card>
      </div>

      <div className="grid gap-3 [grid-template-columns:repeat(auto-fit,minmax(320px,1fr))]">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Recent security events</CardTitle>
          </CardHeader>
          {loading || !data ? (
            <CardBody>
              <Skeleton className="h-48" />
            </CardBody>
          ) : (
            <EventList events={data.recent_events} />
          )}
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>System health</CardTitle>
          </CardHeader>
          <CardBody className="flex flex-col gap-3 text-[13px]">
            <Row label="API" value={error ? "Unreachable" : "Responding"} good={!error} />
            <Row label="Session store" value={data ? (data.session_store === "redis" ? "Redis" : "SQLite fallback") : "–"} />
            <Row label="Audit log" value={data ? `${data.audit_entries.toLocaleString()} entries` : "–"} />
            <Row label="Refresh" value={`Every ${REFRESH_MS / 1000} s`} />
            <Row label="Verifier error rate" value="9.5% EER" />
            <p className="m-0 border-t border-hairline pt-3 text-xs leading-relaxed text-fg-muted">
              The error rate is from the CMU keystroke benchmark (51 typists), not measured on this deployment's students.
            </p>
          </CardBody>
        </Card>
      </div>
    </div>
  );
}

function Legend({ color, label, dashed }: { color: string; label: string; dashed?: boolean }) {
  return (
    <span className="flex items-center gap-1.5 text-xs text-fg-muted">
      <span className="w-3.5" style={dashed ? { borderTop: `2px dashed ${color}` } : { height: 2, background: color }} aria-hidden="true" />
      {label}
    </span>
  );
}

function Row({ label, value, good }: { label: string; value: string; good?: boolean }) {
  return (
    <div className="flex justify-between gap-3">
      <span className="text-fg-muted">{label}</span>
      <span className={cn("tabular-nums", good && "text-normal-fg")}>{value}</span>
    </div>
  );
}
