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
