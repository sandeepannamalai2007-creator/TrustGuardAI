import { Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { EventTimeline } from "@/components/EventTimeline";
import { ReasonList } from "@/components/ReasonList";
import { SessionActions } from "@/components/SessionActions";
import { StateBadge } from "@/components/StateBadge";
import { TrustBar } from "@/components/TrustBar";
import { TrustHistoryChart } from "@/components/TrustHistoryChart";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api, type SecurityState, type SessionSummary } from "@/lib/api";
import { cn } from "@/lib/cn";
import { duration, parseUtc, secondsAgo, shortId, STATE_LABEL } from "@/lib/format";
import { usePoll } from "@/lib/usePoll";
import { useThreshold } from "@/lib/useThreshold";

const FILTERS: ("ALL" | SecurityState)[] = ["ALL", "NORMAL", "SUSPICIOUS", "HIGH_RISK", "LOCKED"];
const RANK: Record<SecurityState, number> = { LOCKED: 0, HIGH_RISK: 1, SUSPICIOUS: 2, NORMAL: 3 };

export function Sessions() {
  const [params, setParams] = useSearchParams();
  const selected = params.get("session");
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("ALL");
  const [query, setQuery] = useState("");
  const [showEnded, setShowEnded] = useState(false);
  const threshold = useThreshold();

  const list = usePoll((signal) => api.sessions(!showEnded, signal), 5000, [showEnded]);

  const counts = useMemo(() => {
    const c: Record<string, number> = { ALL: 0, NORMAL: 0, SUSPICIOUS: 0, HIGH_RISK: 0, LOCKED: 0 };
    for (const s of list.data ?? []) {
      c.ALL += 1;
      c[s.security_state] += 1;
    }
    return c;
  }, [list.data]);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (list.data ?? [])
      .filter((s) => filter === "ALL" || s.security_state === filter)
      .filter((s) => !q || [s.name, s.user_id, s.session_id ?? ""].some((v) => v.toLowerCase().includes(q)))
      .sort((a, b) => RANK[a.security_state] - RANK[b.security_state] || (a.trust_score ?? 101) - (b.trust_score ?? 101));
  }, [list.data, filter, query]);

  const select = (s: SessionSummary) => s.session_id && setParams({ session: s.session_id });

  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-wrap items-end gap-4">
        <div className="mr-auto flex flex-col gap-1.5">
          <h1 className="text-2xl font-semibold tracking-tight">Sessions</h1>
          <p className="text-fg-muted">{showEnded ? "Every session, including ended ones" : "Every student currently writing, with their live trust score"}</p>
        </div>
        <label className="flex items-center gap-2 text-[13px] text-fg-muted">
          <input type="checkbox" checked={showEnded} onChange={(e) => setShowEnded(e.target.checked)} className="size-4 accent-[#6E9BFF]" />
          Include ended sessions
        </label>
      </header>

      <div className="flex flex-wrap items-center gap-2.5">
        <label className="flex h-9 max-w-80 flex-[1_1_240px] items-center gap-2 rounded-control border border-line bg-surface px-3 text-fg-subtle">
          <Search size={16} aria-hidden="true" />
          <input
            aria-label="Search sessions"
            placeholder="Name, roll number or session ID"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="min-w-0 flex-1 bg-transparent text-[13px] text-fg outline-none placeholder:text-fg-subtle"
          />
        </label>
        <div role="group" aria-label="Filter by state" className="flex flex-wrap gap-1.5">
          {FILTERS.map((f) => (
            <button
              key={f}
              type="button"
              aria-pressed={filter === f}
              aria-label={`${f === "ALL" ? "All" : STATE_LABEL[f]} (${counts[f]})`}
              onClick={() => setFilter(f)}
              className={cn(
                "flex h-8 items-center gap-1.5 rounded-control border px-3 text-[13px]",
                filter === f ? "border-signal bg-signal-soft text-fg" : "border-line bg-surface text-fg-muted hover:text-fg",
              )}
            >
              {f === "ALL" ? "All" : STATE_LABEL[f]}
              <span className="tabular-nums text-fg-subtle">{counts[f]}</span>
            </button>
          ))}
        </div>
      </div>

      {list.error && (
        <p role="alert" className="m-0 rounded-panel border border-[#5a2a2e] bg-locked-bg px-4 py-3 text-[13px] text-[#ffb4b4]">
          {list.error.message}
        </p>
      )}

      <div className="grid items-start gap-3 [grid-template-columns:repeat(auto-fit,minmax(360px,1fr))]">
        <Card className="overflow-x-auto xl:col-span-2" aria-label="Session list">
          {list.loading ? (
            <div className="flex flex-col gap-2 p-4">
              {[0, 1, 2, 3, 4].map((i) => (
                <Skeleton key={i} className="h-10" />
              ))}
            </div>
          ) : rows.length === 0 ? (
            <EmptyList hasAny={(list.data ?? []).length > 0} showEnded={showEnded} />
          ) : (
            <table className="w-full min-w-[680px] border-collapse text-[13px]">
              <thead>
                <tr className="text-left text-fg-muted">
                  <th className="px-4 py-3 font-medium">Student</th>
                  <th className="px-2 py-3 font-medium">Session</th>
                  <th className="px-2 py-3 font-medium">Device</th>
                  <th className="px-2 py-3 font-medium">Duration</th>
                  <th className="w-40 px-2 py-3 font-medium">Trust</th>
                  <th className="py-3 pr-4 pl-2 font-medium">State</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => {
                  const isSel = s.session_id === selected;
                  return (
                    <tr key={s.session_id ?? s.user_id} onClick={() => select(s)} className={cn("cursor-pointer border-t border-hairline", isSel ? "bg-[#1a2030]" : "hover:bg-[#181d28]")}>
                      <td className="px-4 py-2.5">
                        <button type="button" aria-pressed={isSel} onClick={(e) => { e.stopPropagation(); select(s); }} className="flex flex-col items-start gap-0.5 text-left">
                          <span className="font-medium">{s.name}</span>
                          {s.name !== s.user_id && <span className="text-xs text-fg-subtle">{s.user_id}</span>}
                        </button>
                      </td>
                      <td className="px-2 py-2.5 font-mono text-xs text-fg-muted">{shortId(s.session_id)}</td>
                      <td className="px-2 py-2.5 text-fg-muted">{s.device ?? "Unknown"}</td>
                      <td className="px-2 py-2.5 tabular-nums text-fg-muted">{s.active ? duration(s.duration_s) : "Ended"}</td>
                      <td className="px-2 py-2.5">{s.enrolling ? <span className="text-fg-subtle">Enrolling</span> : <TrustBar value={s.trust_score} threshold={threshold} />}</td>
                      <td className="py-2.5 pr-4 pl-2">
                        <StateBadge state={s.security_state} enrolling={s.enrolling} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </Card>
        <SessionPanel sessionId={selected} threshold={threshold} onChanged={list.refresh} />
      </div>
    </div>
  );
}

function EmptyList({ hasAny, showEnded }: { hasAny: boolean; showEnded: boolean }) {
  return (
    <div className="flex flex-col items-center gap-1.5 px-6 py-14 text-center">
      <p className="m-0 font-semibold">{hasAny ? "No sessions match" : showEnded ? "No sessions yet" : "Nobody is writing right now"}</p>
      <p className="m-0 max-w-sm text-[13px] leading-relaxed text-fg-muted">
        {hasAny
          ? "Clear the search or pick another state."
          : "Sessions appear here as soon as a student signs in and starts typing. Ended sessions are hidden unless you include them."}
      </p>
    </div>
  );
}

export function SessionPanel({ sessionId, threshold, onChanged }: { sessionId: string | null; threshold: number; onChanged?: () => void }) {
  const detail = usePoll((signal) => (sessionId ? api.session(sessionId, signal) : Promise.resolve(undefined)), 5000, [sessionId]);

  if (!sessionId) {
    return (
      <Card className="flex flex-col items-center gap-1.5 px-6 py-12 text-center">
        <p className="m-0 font-semibold">Select a session</p>
        <p className="m-0 text-[13px] text-fg-muted">Its trust history, the reasons behind its state and the actions you can take appear here.</p>
      </Card>
    );
  }
  if (detail.error && !detail.data) {
    return (
      <Card className="px-5 py-6 text-[13px]" role="alert">
        {detail.error.message}
      </Card>
    );
  }
  const d = detail.data;
  if (!d) return <Skeleton className="h-[480px] rounded-panel" />;

  return (
    <Card aria-label="Selected session" className="flex flex-col gap-4 border-line-strong p-5">
      <div className="flex items-start gap-3">
        <div className="mr-auto flex flex-col gap-1">
          <h2 className="text-base font-semibold">{d.name}</h2>
          <span className="text-xs text-fg-muted">
            {d.name !== d.user_id && `${d.user_id}, `}session <span className="font-mono">{shortId(d.session_id)}</span>
            {d.last_seen_at && `, seen ${secondsAgo(parseUtc(d.last_seen_at))}`}
          </span>
        </div>
        <StateBadge state={d.security_state} enrolling={d.enrolling} />
      </div>
      <div className="grid grid-cols-3 gap-2">
        <Stat label="Trust now" value={d.trust_score === null ? "–" : Math.round(d.trust_score)} warn={d.trust_score !== null && d.trust_score < threshold} />
        <Stat label="Low windows" value={d.low_windows} />
        <Stat label="Account" value={d.account_locked ? "Locked" : "Open"} warn={d.account_locked} />
      </div>
      {d.account_locked && d.account_lock_reason && <p className="m-0 text-[13px] text-locked-fg">Locked for review: {d.account_lock_reason}.</p>}
      <div className="flex flex-col gap-1.5">
        <span className="text-[13px] font-medium">Trust history</span>
        <TrustHistoryChart points={d.trust_history} threshold={threshold} height={150} />
      </div>
      <div className="flex flex-col gap-2">
        <span className="text-[13px] font-medium">Latest window</span>
        <ReasonList reasons={d.explanations} />
      </div>
      <div className="flex flex-col gap-2">
        <span className="text-[13px] font-medium">Timeline</span>
        <EventTimeline events={d.events} />
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-hairline pt-4">
        <SessionActions
          detail={d}
          onChanged={() => {
            detail.refresh();
            onChanged?.();
          }}
        />
        {d.security_state !== "NORMAL" && (
          <Link to={`/threats?session=${d.session_id}`} className="ml-auto text-[13px] text-[#8fb3ff] hover:text-[#b7ceff]">
            Open in Threats
          </Link>
        )}
      </div>
    </Card>
  );
}

function Stat({ label, value, warn }: { label: string; value: string | number; warn?: boolean }) {
  return (
    <div className="flex flex-col gap-1 rounded-control bg-raised p-2.5">
      <span className="text-xs text-fg-muted">{label}</span>
      <span className={cn("text-xl font-semibold tabular-nums", warn && "text-high-fg")}>{value}</span>
    </div>
  );
}
