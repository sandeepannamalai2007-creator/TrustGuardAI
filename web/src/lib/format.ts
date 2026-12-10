import type { SecurityState } from "./api";

/** API timestamps are naive UTC ("2026-12-04T10:30:00"). */
export function parseUtc(ts: string): Date {
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(ts) ? ts : `${ts}Z`);
}

export function clockTime(ts: string | Date, withSeconds = true): string {
  const d = typeof ts === "string" ? parseUtc(ts) : ts;
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", ...(withSeconds ? { second: "2-digit" } : {}), hour12: false });
}

export function secondsAgo(d: Date, now = new Date()): string {
  const s = Math.max(0, Math.round((now.getTime() - d.getTime()) / 1000));
  if (s < 60) return `${s} s ago`;
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min ago` : `${Math.round(m / 60)} h ago`;
}

export const STATE_LABEL: Record<SecurityState, string> = {
  NORMAL: "Normal",
  SUSPICIOUS: "Suspicious",
  HIGH_RISK: "High risk",
  LOCKED: "Locked",
};

/** Plain-language names for audit actions. Unknown actions fall back to the raw name. */
const ACTION_LABEL: Record<string, string> = {
  login: "Sign-in",
  register: "Account created",
  admin_login: "Admin sign-in",
  session_end: "Signed out",
  session_lock: "Locked",
  session_unlock: "Unlocked",
  account_unlock: "Account unlocked",
  step_up_success: "Step-up passed",
  step_up_failure: "Step-up failed",
  implausible_timings: "Forged timings",
  phrase_enrolled: "Signature enrolled",
  policy_update: "Policy changed",
  admin_override: "Admin action",
  export_generated: "Export",
};
export function actionLabel(action: string, result: string): string {
  if (action === "login" && result === "FAILURE") return "Sign-in failed";
  return ACTION_LABEL[action] ?? action.replace(/_/g, " ");
}

export type Tone = "normal" | "suspicious" | "high" | "locked" | "info" | "neutral";
export function actionTone(action: string, result: string): Tone {
  if (action === "session_lock" || action === "implausible_timings") return "locked";
  if (result === "FAILURE") return action === "step_up_failure" ? "suspicious" : "locked";
  if (action === "step_up_success" || action === "phrase_enrolled") return "normal";
  if (["session_unlock", "account_unlock", "policy_update", "admin_login", "admin_override"].includes(action)) return "info";
  return "neutral";
}

export function duration(seconds: number): string {
  const m = Math.floor(seconds / 60);
  if (m < 1) return `${Math.round(seconds)} s`;
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h ${m % 60} min`;
}

export function shortId(id: string | null): string {
  return id ? id.slice(0, 8) : "–";
}

export const STATE_TONE: Record<SecurityState, Tone> = {
  NORMAL: "normal",
  SUSPICIOUS: "suspicious",
  HIGH_RISK: "high",
  LOCKED: "locked",
};

const FEATURE: Record<string, { label: string; unit: string; more: string; less: string }> = {
  avg_dwell_time_ms: { label: "Average hold time", unit: "ms", more: "Keys are held longer than usual", less: "Keys are released faster than usual" },
  std_dwell_time_ms: { label: "Hold time spread", unit: "ms", more: "Hold times are less even than usual", less: "Hold times are more even than usual" },
  avg_flight_time_ms: { label: "Average gap between keys", unit: "ms", more: "Gaps between keys are longer than usual", less: "Gaps between keys are shorter than usual" },
  std_flight_time_ms: { label: "Gap spread", unit: "ms", more: "The rhythm is less even than usual", less: "The rhythm is more even than usual" },
  typing_speed_cps: { label: "Typing speed", unit: "keys/s", more: "Typing is faster than usual", less: "Typing is slower than usual" },
  dwell_flight_ratio: { label: "Hold to gap ratio", unit: "", more: "Holds are long relative to gaps", less: "Holds are short relative to gaps" },
  pause_frequency: { label: "Pauses per 10 keys", unit: "", more: "More pauses than usual", less: "Fewer pauses than usual" },
  dwell_q10_ms: { label: "10th-percentile hold time", unit: "ms", more: "Fastest key holds are longer than usual", less: "Fastest key holds are shorter than usual" },
  dwell_q50_ms: { label: "Median hold time", unit: "ms", more: "Median key hold is longer than usual", less: "Median key hold is shorter than usual" },
  dwell_q90_ms: { label: "90th-percentile hold time", unit: "ms", more: "Longest key holds are longer than usual", less: "Longest key holds are shorter than usual" },
  flight_q10_ms: { label: "10th-percentile gap", unit: "ms", more: "Fastest key gaps are longer than usual", less: "Fastest key gaps are shorter than usual" },
  flight_q50_ms: { label: "Median gap between keys", unit: "ms", more: "Median gap between keys is longer than usual", less: "Median gap between keys is shorter than usual" },
  flight_q90_ms: { label: "90th-percentile gap", unit: "ms", more: "Longest key gaps are longer than usual", less: "Longest key gaps are shorter than usual" },
};

export interface Reason {
  text: string;            // plain-language sentence
  feature?: string;        // e.g. "Average gap between keys"
  current?: string;
  baseline?: string;
  spread?: number;         // how many of the student's usual variations away
}

const EXPLAIN = /^(?:Most different from your baseline -> )?(\w+): ([\d.]+) vs baseline ([\d.]+)(?: \(([\d.]+)x typical variation\))?$/;

/** Turn the verifier's explanation strings into sentences a proctor can read. */
export function describeReason(raw: string): Reason {
  const m = EXPLAIN.exec(raw.trim());
  const f = m && FEATURE[m[1]];
  if (!m || !f) return { text: raw };
  const current = Number(m[2]);
  const baseline = Number(m[3]);
  const fmt = (v: number) => `${Number.isInteger(v) ? v : v.toFixed(1)}${f.unit ? ` ${f.unit}` : ""}`;
  const spread = m[4] ? Number(m[4]) : undefined;
  return {
    text: `${current >= baseline ? f.more : f.less}: ${fmt(current)} against a baseline of ${fmt(baseline)}.`,
    feature: f.label,
    current: fmt(current),
    baseline: fmt(baseline),
    spread,
  };
}

export const SEVERITY_LABEL = { critical: "Critical", high: "High", medium: "Medium" } as const;
export const SEVERITY_TONE: Record<keyof typeof SEVERITY_LABEL, Tone> = { critical: "locked", high: "high", medium: "suspicious" };

