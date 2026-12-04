import { Search, ShieldAlert, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { PinDialog } from "@/components/PinDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api, type ChainCheck } from "@/lib/api";
import { cn } from "@/lib/cn";
import { actionLabel, actionTone, clockTime, parseUtc } from "@/lib/format";
import { usePoll } from "@/lib/usePoll";

/** Filter chips: label -> audit action. */
const FILTERS: { label: string; action?: string }[] = [
  { label: "All" },
  { label: "Sign-ins", action: "login" },
  { label: "Locks", action: "session_lock" },
  { label: "Unlocks", action: "session_unlock" },
  { label: "Step-up failed", action: "step_up_failure" },
  { label: "Forged timings", action: "implausible_timings" },
  { label: "Policy changes", action: "policy_update" },
  { label: "Exports", action: "export_generated" },
];

export function AuditLog() {
  const [action, setAction] = useState<string>();
  const [typed, setTyped] = useState("");
  const [q, setQ] = useState("");
  const [pages, setPages] = useState<number[]>([]); // before_id stack; empty = newest page
  const [exporting, setExporting] = useState(false);
  const [notice, setNotice] = useState<string>();

  // Search after typing pauses, and go back to the newest page when filters change.
  useEffect(() => {
    const t = setTimeout(() => setQ(typed.trim()), 300);
    return () => clearTimeout(t);
  }, [typed]);
  useEffect(() => setPages([]), [action, q]);

  const beforeId = pages.at(-1);
  const page = usePoll((signal) => api.audit({ action, q, beforeId }, signal), beforeId ? 60_000 : 10_000, [action, q, beforeId]);
  const chain = usePoll((signal) => api.verifyAudit(signal), 60_000);

  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-wrap items-end gap-4">
        <div className="mr-auto flex max-w-2xl flex-col gap-1.5">
          <h1 className="text-2xl font-semibold tracking-tight">Audit log</h1>
          <p className="leading-relaxed text-fg-muted">
            Every sign-in, trust change and admin action. Entries are chained, so editing or deleting one breaks every hash after it.
          </p>
        </div>
        <Button onClick={() => setExporting(true)}>Export CSV</Button>
      </header>

      <ChainStatus check={chain.data} error={chain.error} loading={chain.loading} onRecheck={chain.refresh} checkedAt={chain.updatedAt} />

      {notice && (
        <p role="status" className="m-0 text-[13px] text-normal-fg">
          {notice}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2.5">
        <label className="flex h-9 max-w-80 flex-[1_1_240px] items-center gap-2 rounded-control border border-line bg-surface px-3 text-fg-subtle">
          <Search size={16} aria-hidden="true" />
          <input
            aria-label="Search the audit log"
            placeholder="Actor, target or detail"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            className="min-w-0 flex-1 bg-transparent text-[13px] text-fg outline-none placeholder:text-fg-subtle"
          />
        </label>
        <div role="group" aria-label="Filter by event type" className="flex flex-wrap gap-1.5">
          {FILTERS.map((f) => (
            <button
              key={f.label}
              type="button"
              aria-pressed={action === f.action}
              onClick={() => setAction(f.action)}
              className={cn(
                "h-8 rounded-control border px-3 text-[13px]",
                action === f.action ? "border-signal bg-signal-soft text-fg" : "border-line bg-surface text-fg-muted hover:text-fg",
              )}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      {page.error && (
        <p role="alert" className="m-0 rounded-panel border border-[#5a2a2e] bg-locked-bg px-4 py-3 text-[13px] text-[#ffb4b4]">
          {page.error.message}
        </p>
      )}

      <Card aria-label="Audit entries" className="overflow-x-auto">
        {page.loading ? (
          <div className="flex flex-col gap-2 p-4">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <Skeleton key={i} className="h-9" />
            ))}
          </div>
        ) : !page.data?.items.length ? (
          <p className="m-0 px-6 py-14 text-center text-[13px] text-fg-muted">No entries match. Clear the search or choose another type.</p>
        ) : (
          <table className="w-full min-w-[860px] border-collapse text-[13px]">
            <thead>
              <tr className="text-left text-fg-muted">
                <th className="px-4 py-3 font-medium">Time</th>
                <th className="px-2 py-3 font-medium">Event</th>
                <th className="px-2 py-3 font-medium">Actor</th>
                <th className="px-2 py-3 font-medium">Detail</th>
                <th className="py-3 pr-4 pl-2 font-medium">Hash</th>
              </tr>
            </thead>
            <tbody>
              {page.data.items.map((e) => (
                <tr key={e.id} className="border-t border-hairline hover:bg-[#181d28]">
                  <td className="px-4 py-2.5 whitespace-nowrap tabular-nums text-fg-muted" title={parseUtc(e.timestamp).toLocaleString()}>
                    {clockTime(e.timestamp)}
                  </td>
                  <td className="px-2 py-2.5 whitespace-nowrap">
                    <Badge tone={actionTone(e.action, e.result)}>{actionLabel(e.action, e.result)}</Badge>
                  </td>
                  <td className="px-2 py-2.5">{e.actor}</td>
                  <td className="px-2 py-2.5 text-[#c9cfda]">{e.details}</td>
                  <td className="py-2.5 pr-4 pl-2 font-mono text-xs text-fg-subtle" title={e.event_hash ?? undefined}>
                    {e.event_hash?.slice(0, 8)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="flex items-center gap-2.5 border-t border-hairline px-4 py-3 text-[13px] text-fg-muted">
          <span className="mr-auto">{pages.length ? `Page ${pages.length + 1}, older entries` : "Newest entries, updating live"}</span>
          <Button size="sm" disabled={!pages.length} onClick={() => setPages((p) => p.slice(0, -1))}>
            Newer
          </Button>
          <Button size="sm" disabled={!page.data?.next_before_id} onClick={() => setPages((p) => [...p, page.data!.next_before_id!])}>
            Older
          </Button>
        </div>
      </Card>

      {exporting && (
        <PinDialog
          title="Export the audit log?"
          description={`Downloads up to 10,000 entries${action || q ? " matching the current filters" : ""} as CSV, with each entry's hash. The export itself is recorded in the log.`}
          confirmLabel="Export CSV"
          onConfirm={async (pin) => {
            const blob = await api.exportAudit({ action, q }, pin);
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = "trustguard_audit_log.csv";
            a.click();
            URL.revokeObjectURL(url);
          }}
          onClose={() => setExporting(false)}
          onDone={() => {
            setExporting(false);
            setNotice("Export downloaded.");
            page.refresh();
          }}
        />
      )}
    </div>
  );
}

function ChainStatus({ check, error, loading, onRecheck, checkedAt }: { check?: ChainCheck; error?: Error; loading: boolean; onRecheck: () => void; checkedAt?: Date }) {
  if (loading) return <Skeleton className="h-16 rounded-panel" />;
  const ok = check?.valid && !error;
  return (
    <div
      role="status"
      className={cn(
        "flex flex-wrap items-center gap-3.5 rounded-panel border px-[18px] py-3.5",
        ok ? "border-[#1e4a33] bg-[#0f1d16]" : "border-[#5a2a2e] bg-locked-bg",
      )}
    >
      {ok ? <ShieldCheck size={20} className="text-normal" aria-hidden="true" /> : <ShieldAlert size={20} className="text-locked" aria-hidden="true" />}
      <div className="mr-auto flex flex-col gap-0.5">
        <span className={cn("font-semibold", ok ? "text-normal-fg" : "text-locked-fg")}>
          {error
            ? "Couldn't check the chain"
            : ok
              ? `Chain intact: ${check!.total_records.toLocaleString()} entries checked`
              : `Chain broken at entry ${check?.record_id}`}
        </span>
        <span className="text-xs text-fg-muted">
          {error
            ? error.message
            : ok
              ? <>Checked {checkedAt ? clockTime(checkedAt) : ""}{check?.latest_hash && <>. Latest hash <span className="font-mono">{check.latest_hash.slice(0, 12)}</span></>}</>
              : `${check?.reason} Entries from here on can't be trusted; investigate before relying on them.`}
        </span>
      </div>
      <Button size="sm" variant="ghost" onClick={onRecheck}>
        Check again
      </Button>
    </div>
  );
}
