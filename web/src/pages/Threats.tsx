import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { EventTimeline } from "@/components/EventTimeline";
import { ReasonList } from "@/components/ReasonList";
import { SessionActions } from "@/components/SessionActions";
import { TrustHistoryChart } from "@/components/TrustHistoryChart";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api, type SecurityState, type Threat } from "@/lib/api";
import { cn } from "@/lib/cn";
import { clockTime, describeReason, SEVERITY_LABEL, SEVERITY_TONE, shortId } from "@/lib/format";
import { usePoll } from "@/lib/usePoll";
import { useThreshold } from "@/lib/useThreshold";

const RANGES = [
  { hours: 1, label: "Last hour" },
  { hours: 24, label: "24 hours" },
  { hours: 168, label: "7 days" },
];

const DOT = { critical: "#FF6B6B", high: "#FF8A4C", medium: "#F2B33D" } as const;

const HEADLINE: Record<Exclude<SecurityState, "NORMAL">, string> = {
  SUSPICIOUS: "typing has drifted from their profile",
  HIGH_RISK: "typing no longer matches their profile",
  LOCKED: "session locked, waiting for review",
};

const NEXT_STEP: Record<Exclude<SecurityState, "NORMAL">, string> = {
  SUSPICIOUS:
    "No action needed yet. The student is asked to confirm with their typing signature or PIN; watch whether trust recovers. Tiredness or a new keyboard can cause this too.",
  HIGH_RISK: "Ask an invigilator to check the student's ID at their seat. Lock the session if someone else is typing.",
  LOCKED:
    "Check the student's identity in person. Unlock only once you're sure it's them; the lock, its reason and your unlock all stay in the audit log.",
};

export function Threats() {
  const [params, setParams] = useSearchParams();
  const [hours, setHours] = useState(24);
  const [notice, setNotice] = useState<string>();
  const threshold = useThreshold();
  const threats = usePoll((signal) => api.threats(hours, signal), 5000, [hours]);

  const list = threats.data ?? [];
  const selectedId = params.get("session") ?? list[0]?.session.session_id ?? null;
  const selected = list.find((t) => t.session.session_id === selectedId);

  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-wrap items-end gap-4">
        <div className="mr-auto flex max-w-2xl flex-col gap-1.5">
          <h1 className="text-2xl font-semibold tracking-tight">Threats</h1>
          <p className="leading-relaxed text-fg-muted">
            Sessions whose typing stopped matching the enrolled student. Review before acting: the model flags, a person decides.
          </p>
        </div>
        <div role="group" aria-label="Time range" className="flex rounded-control border border-line bg-surface p-[3px]">
          {RANGES.map((r) => (
            <button
              key={r.hours}
              type="button"
              aria-pressed={hours === r.hours}
              onClick={() => setHours(r.hours)}
              className={cn("h-[30px] rounded-[6px] px-3 text-[13px]", hours === r.hours ? "bg-[#252c3d] font-medium text-fg" : "text-fg-muted hover:text-fg")}
            >
              {r.label}
            </button>
          ))}
        </div>
      </header>

      {notice && (
        <p role="status" className="m-0 flex items-center gap-3 rounded-panel border border-[#1e4a33] bg-[#0f1d16] px-4 py-3 text-[13px] text-normal-fg">
          <span className="mr-auto">{notice}</span>
          <button type="button" onClick={() => setNotice(undefined)} className="text-normal-fg underline-offset-2 hover:underline">
            Dismiss
          </button>
        </p>
      )}

      {threats.error && (
        <p role="alert" className="m-0 rounded-panel border border-[#5a2a2e] bg-locked-bg px-4 py-3 text-[13px] text-[#ffb4b4]">
          {threats.error.message}
        </p>
      )}

      {threats.loading ? (
        <Skeleton className="h-96 rounded-panel" />
      ) : list.length === 0 ? (
        <Card className="flex flex-col items-center gap-1.5 px-6 py-16 text-center">
          <p className="m-0 text-base font-semibold">No flagged sessions</p>
          <p className="m-0 max-w-md text-[13px] leading-relaxed text-fg-muted">
            Every session in this period stayed Normal. A session appears here as soon as its trust stays below the threshold for a run
            of windows, or its typing looks scripted.
          </p>
        </Card>
      ) : (
        <div className="grid items-start gap-4 [grid-template-columns:repeat(auto-fit,minmax(300px,1fr))]">
          <section aria-label="Flagged sessions" className="flex min-w-0 flex-col gap-2">
            <p className="m-0 px-0.5 text-[13px] text-fg-muted">
              {list.length} flagged, most severe first
            </p>
            {list.map((t) => (
              <ThreatItem key={t.session.session_id} threat={t} selected={t.session.session_id === selectedId} onSelect={() => setParams({ session: t.session.session_id! })} />
            ))}
          </section>
          {selected ? (
            <ThreatDetail
              threat={selected}
              threshold={threshold}
              onChanged={(message) => {
                setNotice(message);
                threats.refresh();
              }}
            />
          ) : (
            <Card className="px-6 py-10 text-center text-[13px] text-fg-muted lg:col-span-2">
              That session isn't flagged in this period any more. <Link to="/sessions" className="text-[#8fb3ff]">Find it in Sessions</Link>.
            </Card>
          )}
        </div>
      )}
    </div>
  );
}

function ThreatItem({ threat: t, selected, onSelect }: { threat: Threat; selected: boolean; onSelect: () => void }) {
  const first = t.reasons[0] ? describeReason(t.reasons[0]).text : "No explanation recorded.";
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onSelect}
      className={cn(
        "flex w-full flex-col items-start gap-1.5 rounded-[10px] border px-4 py-3.5 text-left",
        selected ? "border-signal bg-signal-soft" : "border-line bg-surface hover:border-line-strong",
      )}
    >
      <span className="flex w-full items-center gap-2">
        <span className="size-2 shrink-0 rounded-full" style={{ background: DOT[t.severity] }} aria-hidden="true" />
        <span className="font-semibold">{t.session.name}</span>
        <span className="ml-auto text-xs tabular-nums text-fg-subtle">{t.detected_at ? clockTime(t.detected_at, false) : ""}</span>
      </span>
      <span className="text-[13px] leading-snug text-fg-muted">{first}</span>
      <span className="text-xs text-fg-subtle">
        {SEVERITY_LABEL[t.severity]} severity
        {t.session.trust_score !== null && `, trust ${Math.round(t.session.trust_score)}`}
      </span>
    </button>
  );
}

function ThreatDetail({ threat: t, threshold, onChanged }: { threat: Threat; threshold: number; onChanged: (message: string) => void }) {
  const sid = t.session.session_id!;
  const detail = usePoll((signal) => api.session(sid, signal), 5000, [sid]);
  const state = t.session.security_state as Exclude<SecurityState, "NORMAL">;
  const d = detail.data;

  return (
    <Card aria-label="Threat detail" className="flex flex-col border-line-strong lg:col-span-2">
      <div className="flex flex-wrap items-start gap-3 border-b border-hairline px-6 py-5">
        <div className="mr-auto flex flex-col gap-1.5">
          <h2 className="text-lg font-semibold">
            {t.session.name}: {HEADLINE[state]}
          </h2>
          <span className="text-[13px] text-fg-muted">
            {t.session.name !== t.session.user_id && `${t.session.user_id}, `}session <span className="font-mono">{shortId(sid)}</span>
            {t.detected_at && `, last window ${clockTime(t.detected_at)}`}
            {t.session.device && `, ${t.session.device}`}
          </span>
        </div>
        <Badge tone={SEVERITY_TONE[t.severity]} className="px-2.5 py-1 font-semibold">
          {SEVERITY_LABEL[t.severity]} severity
        </Badge>
      </div>

      <div className="flex flex-col gap-6 px-6 py-5">
        <div className="grid gap-2.5 [grid-template-columns:repeat(auto-fit,minmax(140px,1fr))]">
          <Stat label="Trust in last window" value={t.session.trust_score === null ? "–" : `${Math.round(t.session.trust_score)} / 100`} warn={t.session.trust_score !== null && t.session.trust_score < threshold} />
          <Stat label="Accept threshold" value={threshold} />
          <Stat label="Low windows in a row" value={t.session.low_windows} />
          <Stat label="Account" value={d?.account_locked ? "Locked" : "Open"} warn={d?.account_locked} />
        </div>

        <section className="flex flex-col gap-2.5">
          <h3 className="text-sm font-semibold">Why it was flagged</h3>
          <ReasonList reasons={t.reasons} />
          {d?.account_lock_reason && <p className="m-0 text-[13px] text-locked-fg">Account locked: {d.account_lock_reason}.</p>}
        </section>

        <section className="flex flex-col gap-2.5">
          <h3 className="text-sm font-semibold">Trust over this session</h3>
          {d ? <TrustHistoryChart points={d.trust_history} threshold={threshold} height={180} /> : <Skeleton className="h-[180px]" />}
        </section>

        <section className="flex flex-col gap-2.5">
          <h3 className="text-sm font-semibold">Recommended next step</h3>
          <p className="m-0 leading-relaxed text-fg-muted">{NEXT_STEP[state]}</p>
          {d && (
            <SessionActions
              detail={d}
              showNotice={false}
              onChanged={(message) => {
                detail.refresh();
                onChanged(message);
              }}
            />
          )}
        </section>

        <section className="flex flex-col gap-2.5">
          <h3 className="text-sm font-semibold">Timeline</h3>
          {d ? <EventTimeline events={d.events} /> : <Skeleton className="h-24" />}
        </section>
      </div>
    </Card>
  );
}

function Stat({ label, value, warn }: { label: string; value: string | number; warn?: boolean }) {
  return (
    <div className="flex flex-col gap-1 rounded-control bg-raised p-3">
      <span className="text-xs text-fg-muted">{label}</span>
      <span className={cn("text-[22px] font-semibold tabular-nums", warn && "text-high-fg")}>{value}</span>
    </div>
  );
}
