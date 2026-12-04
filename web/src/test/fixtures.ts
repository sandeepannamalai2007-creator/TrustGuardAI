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
