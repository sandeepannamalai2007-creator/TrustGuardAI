import type { Overview } from "@/lib/api";

export function overviewFixture(over: Partial<Overview> = {}): Overview {
  const start = Date.UTC(2026, 11, 4, 9, 0);
  return {
    generated_at: "2026-12-04T10:00:00",
    window_minutes: 60,
    active_sessions: 4,
    states: { NORMAL: 2, SUSPICIOUS: 1, HIGH_RISK: 0, LOCKED: 1 },
    enrolling: 1,
    needs_review: 2,
    locked_accounts: 1,
    average_trust: 78.4,
    accept_threshold: 50,
    step_ups_passed: 3,
    step_ups_failed: 1,
    trust_trend: Array.from({ length: 12 }, (_, i) => ({
      start: new Date(start + i * 5 * 60_000).toISOString().slice(0, 19),
      average: i < 2 ? null : 80 - i,
      lowest: i < 2 ? null : 60 - 2 * i,
      windows: i < 2 ? 0 : 6,
    })),
    recent_events: [
      { id: 9, timestamp: "2026-12-04T09:58:00", actor: "system", action: "session_lock", target: "3f2a9c1e-0000-4000-8000-000000000000", result: "SUCCESS", details: "ravi: Scripted typing detected" },
      { id: 8, timestamp: "2026-12-04T09:57:00", actor: "meera", action: "step_up_failure", target: "abc", result: "FAILURE", details: "Invalid step-up PIN." },
    ],
    audit_entries: 1284,
    session_store: "redis",
    ...over,
  };
}

type Handler = (url: string, init?: RequestInit) => { status: number; body: unknown } | undefined;

/** Replace fetch with a router of canned answers. Unmatched URLs fail the test loudly. */
export function mockApi(handler: Handler) {
  const calls: string[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push(url);
    const answer = handler(url, init);
    if (!answer) throw new Error(`Unexpected request: ${url}`);
    return new Response(JSON.stringify(answer.body), { status: answer.status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}

import type { SessionDetail, SessionSummary, Threat } from "@/lib/api";

export function sessionFixture(over: Partial<SessionSummary> = {}): SessionSummary {
  return {
    session_id: "11111111-aaaa-4bbb-8ccc-000000000001",
    user_id: "21CS001",
    name: "Asha Rao",
    started_at: "2026-12-04T09:00:00",
    last_seen_at: "2026-12-04T09:40:00",
    ended_at: null,
    active: true,
    duration_s: 2400,
    device: "Chrome, Windows",
    security_state: "NORMAL",
    enrolling: false,
    trust_score: 84,
    low_windows: 0,
    explanations: [],
    ...over,
  };
}

export const ravi = sessionFixture({
  session_id: "22222222-aaaa-4bbb-8ccc-000000000002",
  user_id: "21CS087",
  name: "Ravi Kumar",
  security_state: "HIGH_RISK",
  trust_score: 36,
  low_windows: 2,
  explanations: ["Most different from your baseline -> avg_flight_time_ms: 224.0 vs baseline 113.0 (2.9x typical variation)"],
});
export const meera = sessionFixture({
  session_id: "33333333-aaaa-4bbb-8ccc-000000000003",
  user_id: "21CS112",
  name: "Meera Shah",
  security_state: "LOCKED",
  trust_score: 0,
  explanations: ["Key hold and gap times barely vary: scripted typing."],
});

export function detailFixture(s: SessionSummary, over: Partial<SessionDetail> = {}): SessionDetail {
  return {
    ...s,
    trust_history: [
      { timestamp: "2026-12-04T09:30:00", trust_score: 82 },
      { timestamp: "2026-12-04T09:35:00", trust_score: 45 },
      { timestamp: "2026-12-04T09:40:00", trust_score: s.trust_score ?? 0 },
    ],
    events: [{ id: 3, timestamp: "2026-12-04T09:40:00", actor: "system", action: "session_lock", target: s.session_id ?? "", result: "SUCCESS", details: "locked" }],
    account_locked: s.security_state === "LOCKED",
    account_lock_reason: s.security_state === "LOCKED" ? "Scripted typing detected (near-constant key timing)" : null,
    ...over,
  };
}

export function threatOf(s: SessionSummary, severity: Threat["severity"]): Threat {
  return { session: s, severity, detected_at: s.last_seen_at, reasons: s.explanations };
}

/** Answers shared by every signed-in page: the policy and the sidebar's threat badge. */
export function common(url: string) {
  if (url === "/admin/policy") return { status: 200, body: { accept_threshold: 50, adaptive_threshold: false, escalation_windows: 3, deescalation_windows: 2, max_step_up_failures: 2 } };
  return undefined;
}
