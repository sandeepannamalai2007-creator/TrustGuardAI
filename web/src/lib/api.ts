/**
 * Typed client for the TrustGuard admin API. Types mirror backend/api_models.py.
 * The admin token is kept in sessionStorage: it survives a reload, not a closed tab.
 */

export type SecurityState = "NORMAL" | "SUSPICIOUS" | "HIGH_RISK" | "LOCKED";

export interface DashboardEvent {
  id: number;
  timestamp: string;
  actor: string;
  action: string;
  target: string;
  result: string;
  details: string | null;
  event_hash?: string | null;
}

export interface TrendBucket {
  start: string;
  average: number | null;
  lowest: number | null;
  windows: number;
}

export interface Overview {
  generated_at: string;
  window_minutes: number;
  active_sessions: number;
  states: Record<SecurityState, number>;
  enrolling: number;
  needs_review: number;
  locked_accounts: number;
  average_trust: number | null;
  accept_threshold: number;
  step_ups_passed: number;
  step_ups_failed: number;
  trust_trend: TrendBucket[];
  recent_events: DashboardEvent[];
  audit_entries: number;
  session_store: string;
}

export interface SessionSummary {
  session_id: string | null;
  user_id: string;
  name: string;
  started_at: string | null;
  last_seen_at: string | null;
  ended_at: string | null;
  active: boolean;
  duration_s: number;
  device: string | null;
  security_state: SecurityState;
  enrolling: boolean;
  trust_score: number | null;
  low_windows: number;
  explanations: string[];
}

export interface SessionDetail extends SessionSummary {
  trust_history: { timestamp: string; trust_score: number }[];
  events: DashboardEvent[];
  account_locked: boolean;
  account_lock_reason: string | null;
}

export type Severity = "critical" | "high" | "medium";

export interface Threat {
  session: SessionSummary;
  severity: Severity;
  detected_at: string | null;
  reasons: string[];
}

export interface PolicyValues {
  accept_threshold: number;
  adaptive_threshold: boolean;
  escalation_windows: number;
  deescalation_windows: number;
  max_step_up_failures: number;
  max_failed_logins: number;
  login_lockout_minutes: number;
  session_timeout_minutes: number;
  enrollment_retention_days: number;
  trust_log_retention_days: number;
}

export interface Policy extends PolicyValues {
  updated_by: string | null;
  updated_at: string | null;
  limits: Record<string, [number, number]>;
}

export type BehaviorFeature = "avg_dwell_time_ms" | "avg_flight_time_ms" | "typing_speed_cps";

export interface Behavior {
  session_id: string;
  user_id: string;
  name: string;
  enrollment_status: "COMPLETE" | "ENROLLING";
  baseline_windows: number;
  baseline: Partial<Record<BehaviorFeature, { mean: number; spread: number }>>;
  windows: ({ timestamp: string; trust_score: number | null; mouse_velocity_px_s: number | null } & Record<BehaviorFeature, number | null>)[];
}

export interface AuditPage {
  items: DashboardEvent[];
  next_before_id: number | null;
}

export interface ChainCheck {
  valid: boolean;
  status: string;
  total_records: number;
  latest_hash?: string;
  record_id?: number;
  reason?: string;
}

export interface Student {
  user_id: string;
  name: string;
  has_password: boolean;
  enrollment_status: "NOT_STARTED" | "ENROLLING" | "COMPLETE";
  baseline_windows: number;
  signature_samples: number;
  account_locked: boolean;
  account_lock_reason: string | null;
  last_session_at: string | null;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

const TOKEN_KEY = "tg.console.token";

export const tokenStore = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (token: string) => sessionStorage.setItem(TOKEN_KEY, token),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

/** Called when the API rejects the token, so the app can return to sign-in. */
let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

async function request<T>(path: string, init: RequestInit = {}, signal?: AbortSignal, as: "json" | "blob" = "json"): Promise<T> {
  const token = tokenStore.get();
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body) headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);

  let response: Response;
  try {
    response = await fetch(path, { ...init, headers, signal });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "Can't reach the TrustGuard API. Check that the server is running.");
  }

  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* not JSON */
    }
    // Only a rejected token ends the admin session; a wrong PIN on an action is a normal error.
    if (token && (response.status === 401 || (response.status === 403 && detail === "Admin role authorization required"))) {
      onUnauthorized();
    }
    throw new ApiError(response.status, detail);
  }
  return (as === "blob" ? await response.blob() : await response.json()) as T;
}

export const api = {
  adminLogin: (adminPin: string) =>
    request<{ access_token: string }>("/admin/login", {
      method: "POST",
      body: JSON.stringify({ admin_pin: adminPin }),
    }),
  overview: (windowMinutes: number, signal?: AbortSignal) =>
    request<Overview>(`/admin/overview?window_minutes=${windowMinutes}`, {}, signal),
  sessions: (activeOnly: boolean, signal?: AbortSignal) =>
    request<SessionSummary[]>(`/admin/sessions?active_only=${activeOnly}&limit=500`, {}, signal),
  session: (sessionId: string, signal?: AbortSignal) =>
    request<SessionDetail>(`/admin/sessions/${encodeURIComponent(sessionId)}`, {}, signal),
  threats: (hours: number, signal?: AbortSignal) => request<Threat[]>(`/admin/threats?hours=${hours}`, {}, signal),
  policy: (signal?: AbortSignal) => request<Policy>("/admin/policy", {}, signal),

  behavior: (sessionId: string, signal?: AbortSignal) =>
    request<Behavior>(`/admin/sessions/${encodeURIComponent(sessionId)}/behavior`, {}, signal),
  audit: (filters: { action?: string; q?: string; beforeId?: number }, signal?: AbortSignal) => {
    const p = new URLSearchParams({ limit: "50" });
    if (filters.action) p.set("action", filters.action);
    if (filters.q) p.set("q", filters.q);
    if (filters.beforeId) p.set("before_id", String(filters.beforeId));
    return request<AuditPage>(`/admin/audit?${p}`, {}, signal);
  },
  verifyAudit: (signal?: AbortSignal) => request<ChainCheck>("/admin/audit/verify", {}, signal),
  students: (signal?: AbortSignal) => request<Student[]>("/admin/students?limit=1000", {}, signal),

  // Actions: each needs the admin PIN again (the server re-checks it and audit-logs the attempt).
  lockSession: (sessionId: string, adminPin: string) =>
    request<{ status: string }>("/session/override/lock", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, admin_pin: adminPin }),
    }),
  unlockSession: (sessionId: string, adminPin: string) =>
    request<{ status: string }>("/session/override/unlock", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, admin_pin: adminPin }),
    }),
  exportAudit: (filters: { action?: string; q?: string }, adminPin: string) => {
    const p = new URLSearchParams();
    if (filters.action) p.set("action", filters.action);
    if (filters.q) p.set("q", filters.q);
    return request<Blob>(`/admin/audit/export?${p}`, { headers: { "X-Admin-PIN": adminPin } }, undefined, "blob");
  },
  updatePolicy: (changes: Partial<PolicyValues>, adminPin: string) =>
    request<Policy>("/admin/policy", { method: "PUT", body: JSON.stringify({ admin_pin: adminPin, ...changes }) }),
  unlockAccount: (userId: string, adminPin: string) =>
    request<{ status: string }>("/admin/accounts/unlock", {
      method: "POST",
      body: JSON.stringify({ user_id: userId, admin_pin: adminPin }),
    }),
};
