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

async function request<T>(path: string, init: RequestInit = {}, signal?: AbortSignal): Promise<T> {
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

  if (response.status === 401 || (response.status === 403 && token && path.startsWith("/admin/") && path !== "/admin/login")) {
    onUnauthorized();
  }
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

export const api = {
  adminLogin: (adminPin: string) =>
    request<{ access_token: string }>("/admin/login", {
      method: "POST",
      body: JSON.stringify({ admin_pin: adminPin }),
    }),
  overview: (windowMinutes: number, signal?: AbortSignal) =>
    request<Overview>(`/admin/overview?window_minutes=${windowMinutes}`, {}, signal),
};
