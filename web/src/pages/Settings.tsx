import { Monitor } from "lucide-react";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { PinDialog } from "@/components/PinDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api, type Policy, type PolicyValues, type Student } from "@/lib/api";
import { cn } from "@/lib/cn";
import { clockTime, parseUtc } from "@/lib/format";
import { usePoll } from "@/lib/usePoll";

const TABS = [
  { id: "policy", label: "Security policy" },
  { id: "users", label: "Users" },
  { id: "devices", label: "Devices", planned: true },
  { id: "step-up", label: "Step-up methods" },
] as const;
type TabId = (typeof TABS)[number]["id"];

export function Settings() {
  const [params, setParams] = useSearchParams();
  const tab = (TABS.find((t) => t.id === params.get("tab"))?.id ?? "policy") as TabId;
  return (
    <div className="flex max-w-[1000px] flex-col gap-5">
      <header className="flex flex-col gap-1.5">
        <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
        <p className="text-fg-muted">Rules that decide when a student is challenged or locked, and who can use TrustGuard</p>
      </header>
      <div role="tablist" aria-label="Settings sections" className="flex flex-wrap gap-1 border-b border-line">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            type="button"
            id={`tab-${t.id}`}
            aria-selected={tab === t.id}
            aria-controls={`panel-${t.id}`}
            onClick={() => setParams({ tab: t.id })}
            className={cn(
              "-mb-px flex h-10 items-center gap-2 border-b-2 px-3.5 text-sm",
              tab === t.id ? "border-signal font-medium text-fg" : "border-transparent text-fg-muted hover:text-fg",
            )}
          >
            {t.label}
            {"planned" in t && <PlannedTag />}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === "policy" && <PolicyPanel />}
        {tab === "users" && <UsersPanel />}
        {tab === "devices" && <DevicesPanel />}
        {tab === "step-up" && <StepUpPanel />}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- security policy
interface Field {
  key: keyof PolicyValues;
  label: string;
  help: string;
  suffix?: string;
}
const SECTIONS: { title: string; fields: Field[] }[] = [
  {
    title: "Continuous verification",
    fields: [
      { key: "accept_threshold", label: "Accept threshold", help: "A typing window scoring below this counts as low trust." },
      { key: "escalation_windows", label: "Low windows before stepping up a state", help: "Normal to Suspicious to High risk to Locked." },
      { key: "deescalation_windows", label: "Good windows before stepping down", help: "Locked never steps down on its own; an admin must unlock it." },
      { key: "max_step_up_failures", label: "Step-up tries before lock", help: "Typing-signature (2x phrase) and PIN attempts together (default 2). Reaching it locks the session and the account." },
    ],
  },
  {
    title: "Accounts",
    fields: [
      { key: "max_failed_logins", label: "Wrong passwords before sign-in pauses", help: "Counted per account." },
      { key: "login_lockout_minutes", label: "Pause length", help: "How long sign-in stays paused.", suffix: "min" },
      { key: "session_timeout_minutes", label: "Sign-in lasts", help: "Lifetime of the token issued at sign-in. Applies to new sign-ins.", suffix: "min" },
    ],
  },
  {
    title: "Data retention",
    fields: [
      { key: "enrollment_retention_days", label: "Keep enrollment windows for", help: "Older raw enrollment windows are deleted by the retention job.", suffix: "days" },
      { key: "trust_log_retention_days", label: "Keep per-window trust logs for", help: "Older trust logs are deleted by the retention job.", suffix: "days" },
    ],
  },
];
const LABEL: Record<string, string> = Object.fromEntries([...SECTIONS.flatMap((s) => s.fields.map((f) => [f.key, f.label])), ["adaptive_threshold", "Per-student adjustment"]]);

function PolicyPanel() {
  const policy = usePoll((signal) => api.policy(signal), 60_000);
  const [draft, setDraft] = useState<PolicyValues>();
  const [confirming, setConfirming] = useState(false);
  const [notice, setNotice] = useState<string>();

  useEffect(() => {
    if (policy.data && !draft) setDraft(policy.data);
  }, [policy.data, draft]);

  const changes = useMemo(() => {
    if (!policy.data || !draft) return {} as Partial<PolicyValues>;
    return Object.fromEntries(
      (Object.keys(draft) as (keyof PolicyValues)[]).filter((k) => k in policy.data! && draft[k] !== policy.data![k as keyof Policy]).map((k) => [k, draft[k]]),
    ) as Partial<PolicyValues>;
  }, [draft, policy.data]);

  const invalid = useMemo(() => {
    if (!draft || !policy.data) return [];
    return Object.entries(policy.data.limits)
      .filter(([k, [lo, hi]]) => {
        const v = draft[k as keyof PolicyValues] as number;
        return !Number.isFinite(v) || v < lo || v > hi;
      })
      .map(([k]) => k);
  }, [draft, policy.data]);

  if (policy.error && !policy.data) return <ErrorNote message={policy.error.message} />;
  if (!policy.data || !draft) return <Skeleton className="h-96 rounded-panel" />;
  const p = policy.data;
  const count = Object.keys(changes).length;

  const set = (key: keyof PolicyValues, value: number | boolean) => {
    setNotice(undefined);
    setDraft((d) => ({ ...d!, [key]: value }));
  };

  return (
    <div className="flex flex-col gap-4">
      <p className="m-0 text-[13px] text-fg-muted">
        {p.updated_by && p.updated_at
          ? `Last changed by ${p.updated_by}, ${parseUtc(p.updated_at).toLocaleString()}. Every change is recorded in the audit log.`
          : "These are the shipped defaults. Every change is recorded in the audit log."}
      </p>
      {notice && (
        <p role="status" className="m-0 rounded-panel border border-[#1e4a33] bg-[#0f1d16] px-4 py-3 text-[13px] text-normal-fg">
          {notice}
        </p>
      )}
      {SECTIONS.map((section) => (
        <Card key={section.title}>
          <h2 className="m-0 border-b border-hairline px-5 py-4 text-[15px] font-semibold">{section.title}</h2>
          {section.fields.map((f) => {
            const [lo, hi] = p.limits[f.key] ?? [0, 9999];
            const bad = invalid.includes(f.key);
            return (
              <SettingRow key={f.key} id={`f-${f.key}`} label={f.label} help={`${f.help} Allowed ${lo} to ${hi}.`} changed={f.key in changes}>
                {f.key === "accept_threshold" && (
                  <input aria-hidden="true" tabIndex={-1} type="range" min={lo} max={hi} value={Number(draft[f.key])} onChange={(e) => set(f.key, Number(e.target.value))} className="flex-1 accent-[#6E9BFF]" />
                )}
                <input
                  id={`f-${f.key}`}
                  type="number"
                  min={lo}
                  max={hi}
                  value={Number.isFinite(draft[f.key] as number) ? String(draft[f.key]) : ""}
                  aria-invalid={bad || undefined}
                  onChange={(e) => set(f.key, e.target.value === "" ? NaN : Number(e.target.value))}
                  className={cn("h-9 w-24 rounded-control border bg-inset px-2.5 text-sm tabular-nums", bad ? "border-locked" : "border-line-strong")}
                />
                {f.suffix && <span className="text-[13px] text-fg-muted">{f.suffix}</span>}
              </SettingRow>
            );
          })}
          {section.title === "Continuous verification" && (
            <SettingRow
              id="f-adaptive"
              label="Per-student adjustment"
              help="Shifts the threshold up to 15 points per student, stricter for very steady typists. Off by default: the CMU benchmark shows it raises window false accepts (66.1% vs 64.3%) with almost unchanged false rejects."
              changed={"adaptive_threshold" in changes}
            >
              <input id="f-adaptive" type="checkbox" checked={draft.adaptive_threshold} onChange={(e) => set("adaptive_threshold", e.target.checked)} className="size-5 accent-[#6E9BFF]" />
            </SettingRow>
          )}
        </Card>
      ))}
      <div className="sticky bottom-0 flex flex-wrap items-center gap-3 border-t border-line bg-ground py-4">
        <span className="mr-auto text-[13px] text-fg-muted" aria-live="polite">
          {invalid.length ? `Fix ${invalid.length} value${invalid.length > 1 ? "s" : ""} outside the allowed range.` : count ? `${count} unsaved change${count > 1 ? "s" : ""}` : "No changes"}
        </span>
        <Button variant="ghost" disabled={!count} onClick={() => setDraft(p)}>
          Discard
        </Button>
        <Button variant="primary" disabled={!count || invalid.length > 0} onClick={() => setConfirming(true)}>
          Save policy
        </Button>
      </div>
      {confirming && (
        <PinDialog
          title="Save the security policy?"
          description={`${Object.entries(changes)
            .map(([k, v]) => `${LABEL[k]}: ${String(p[k as keyof PolicyValues])} to ${String(v)}`)
            .join("; ")}. Applies from the next window, step-up or sign-in.`}
          confirmLabel="Save policy"
          onConfirm={(pin) => api.updatePolicy(changes, pin)}
          onClose={() => setConfirming(false)}
          onDone={(saved) => {
            const next = saved as Policy;
            setConfirming(false);
            policy.setData(next);
            setDraft(next);
            setNotice("Policy saved. It applies from the next window, step-up or sign-in.");
          }}
        />
      )}
    </div>
  );
}

function SettingRow({ id, label, help, changed, children }: { id: string; label: string; help: string; changed?: boolean; children: ReactNode }) {
  return (
    <div className="grid items-center gap-x-8 gap-y-3 border-b border-hairline px-5 py-4 last:border-b-0 [grid-template-columns:repeat(auto-fit,minmax(260px,1fr))]">
      <div className="flex flex-col gap-1">
        <label htmlFor={id} className="flex items-center gap-2 font-medium">
          {label}
          {changed && <Badge tone="info">Changed</Badge>}
        </label>
        <span className="text-[13px] leading-snug text-fg-muted">{help}</span>
      </div>
      <div className="flex items-center gap-3.5">{children}</div>
    </div>
  );
}

// ---------------------------------------------------------------- users
function UsersPanel() {
  const students = usePoll((signal) => api.students(signal), 15_000);
  const [unlocking, setUnlocking] = useState<Student>();
  const [notice, setNotice] = useState<string>();

  if (students.error && !students.data) return <ErrorNote message={students.error.message} />;
  if (!students.data) return <Skeleton className="h-72 rounded-panel" />;
  if (students.data.length === 0) return <Card className="px-6 py-14 text-center text-[13px] text-fg-muted">No accounts yet. Students create one from the student app.</Card>;

  return (
    <div className="flex flex-col gap-3">
      {notice && (
        <p role="status" className="m-0 text-[13px] text-normal-fg">
          {notice}
        </p>
      )}
      <Card className="overflow-x-auto">
        <table className="w-full min-w-[720px] border-collapse text-[13px]">
          <thead>
            <tr className="text-left text-fg-muted">
              <th className="px-4 py-3 font-medium">Student</th>
              <th className="px-2 py-3 font-medium">Typing profile</th>
              <th className="px-2 py-3 font-medium">Signature samples</th>
              <th className="px-2 py-3 font-medium">Last session</th>
              <th className="px-2 py-3 font-medium">Account</th>
              <th className="py-3 pr-4 pl-2">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {students.data.map((s) => (
              <tr key={s.user_id} className="border-t border-hairline">
                <td className="px-4 py-3">
                  <span className="font-medium">{s.name}</span>
                  {s.name !== s.user_id && <span className="block text-xs text-fg-subtle">{s.user_id}</span>}
                </td>
                <td className="px-2 py-3">
                  {s.enrollment_status === "COMPLETE" ? (
                    <span className="text-normal-fg">Complete</span>
                  ) : s.enrollment_status === "ENROLLING" ? (
                    <span className="text-[#b7ceff]">Baseline {s.baseline_windows} of 5</span>
                  ) : (
                    <span className="text-fg-subtle">Not started</span>
                  )}
                </td>
                <td className="px-2 py-3 tabular-nums text-fg-muted">{s.signature_samples || "–"}</td>
                <td className="px-2 py-3 text-fg-muted">{s.last_session_at ? `${parseUtc(s.last_session_at).toLocaleDateString()} ${clockTime(s.last_session_at, false)}` : "Never"}</td>
                <td className="px-2 py-3">
                  {s.account_locked ? (
                    <span className="text-locked-fg" title={s.account_lock_reason ?? undefined}>
                      Locked for review
                    </span>
                  ) : (
                    <span className="text-fg-muted">Open</span>
                  )}
                </td>
                <td className="py-3 pr-4 pl-2 text-right">
                  {s.account_locked && (
                    <Button size="sm" onClick={() => setUnlocking(s)}>
                      Unlock
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      {unlocking && (
        <PinDialog
          title={`Unlock ${unlocking.name}?`}
          description={`Locked because: ${unlocking.account_lock_reason ?? "no reason recorded"}. Unlock only after checking it's really them.`}
          confirmLabel="Unlock account"
          onConfirm={(pin) => api.unlockAccount(unlocking.user_id, pin)}
          onClose={() => setUnlocking(undefined)}
          onDone={() => {
            setNotice(`${unlocking.name} can sign in again.`);
            setUnlocking(undefined);
            students.refresh();
          }}
        />
      )}
    </div>
  );
}

// ---------------------------------------------------------------- devices and step-up methods
function DevicesPanel() {
  return (
    <div className="flex flex-col items-center gap-3 rounded-panel border border-dashed border-line-strong px-8 py-12 text-center">
      <Monitor size={32} strokeWidth={1.6} className="text-fg-subtle" aria-hidden="true" />
      <h2 className="m-0 text-base font-semibold">Device records are not built yet</h2>
      <p className="m-0 max-w-md leading-relaxed text-fg-muted">
        Today each session shows the browser and operating system it signed in from. Planned: a record per device, so a session that moves to a
        new device mid-exam raises its own alert.
      </p>
    </div>
  );
}

function StepUpPanel() {
  const methods = [
    { name: "Typing signature", detail: "The student types trustguard; compared against their enrolled samples.", on: true },
    { name: "Personal PIN", detail: "Set at registration, stored as a scrypt hash.", on: true },
    { name: "Authenticator app", detail: "Six-digit codes from an app such as Google Authenticator.", planned: true },
  ];
  return (
    <Card>
      <h2 className="m-0 border-b border-hairline px-5 py-4 text-[15px] font-semibold">Ways a student can confirm it's them</h2>
      {methods.map((m) => (
        <div key={m.name} className="flex items-center gap-4 border-b border-hairline px-5 py-4 last:border-b-0">
          <div className={cn("mr-auto flex flex-col gap-1", m.planned && "text-fg-subtle")}>
            <span className="flex items-center gap-2 font-medium">
              {m.name}
              {m.planned && <PlannedTag />}
            </span>
            <span className="text-[13px] text-fg-muted">{m.detail}</span>
          </div>
          {m.on ? <Badge tone="normal">On</Badge> : <Badge tone="neutral">Off</Badge>}
        </div>
      ))}
      <p className="m-0 px-5 py-4 text-xs leading-relaxed text-fg-muted">Both available methods are always on today; choosing per exam is planned.</p>
    </Card>
  );
}

function PlannedTag() {
  return <span className="rounded-[5px] border border-line-strong px-1.5 text-[11px] font-normal text-fg-muted">Planned</span>;
}

function ErrorNote({ message }: { message: string }) {
  return (
    <p role="alert" className="m-0 rounded-panel border border-[#5a2a2e] bg-locked-bg px-4 py-3 text-[13px] text-[#ffb4b4]">
      {message}
    </p>
  );
}
