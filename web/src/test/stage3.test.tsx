import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { AppRoutes } from "@/App";
import { AuthProvider } from "@/auth";
import { tokenStore, type Behavior, type Policy, type Student } from "@/lib/api";
import { spreads } from "@/pages/Behavior";
import { common, mockApi, ravi, sessionFixture } from "./fixtures";

function renderAt(path: string) {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </AuthProvider>,
  );
}

beforeEach(() => tokenStore.set("tok"));

// ------------------------------------------------------------------ behavior
const behavior: Behavior = {
  session_id: ravi.session_id!,
  user_id: ravi.user_id,
  name: ravi.name,
  enrollment_status: "COMPLETE",
  baseline_windows: 5,
  baseline: {
    avg_dwell_time_ms: { mean: 100, spread: 10 },
    avg_flight_time_ms: { mean: 140, spread: 20 },
    typing_speed_cps: { mean: 4.5, spread: 0.5 },
  },
  windows: [
    { timestamp: "2026-12-04T09:00:00", trust_score: 82, avg_dwell_time_ms: 102, avg_flight_time_ms: 138, typing_speed_cps: 4.6, mouse_velocity_px_s: 0 },
    { timestamp: "2026-12-04T09:00:05", trust_score: 31, avg_dwell_time_ms: 131, avg_flight_time_ms: 145, typing_speed_cps: 3.2, mouse_velocity_px_s: 0 },
  ],
};

describe("behavior", () => {
  it("summarises which features drifted in the latest window", async () => {
    mockApi((url) => {
      if (url.startsWith("/admin/sessions?")) return { status: 200, body: [ravi] };
      if (url.endsWith("/behavior")) return { status: 200, body: behavior };
      if (url.startsWith("/admin/threats")) return { status: 200, body: [] };
      return common(url);
    });
    renderAt("/behavior");
    expect(await screen.findByText(/this student is holding keys longer \(3\.1 spreads\), typing slower \(2\.6 spreads\)/)).toBeInTheDocument();
    expect(screen.getByText("100 ms baseline, 131 ms now")).toBeInTheDocument();
    expect(screen.getByText("Not used in scoring")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: /Distance from baseline/ })).toBeInTheDocument();
  });

  it("waits for enrollment before comparing", async () => {
    mockApi((url) => {
      if (url.startsWith("/admin/sessions?")) return { status: 200, body: [sessionFixture({ enrolling: true })] };
      if (url.endsWith("/behavior")) return { status: 200, body: { ...behavior, enrollment_status: "ENROLLING", baseline: {}, windows: [] } };
      if (url.startsWith("/admin/threats")) return { status: 200, body: [] };
      return common(url);
    });
    renderAt("/behavior");
    expect(await screen.findByText("Baseline not complete")).toBeInTheDocument();
  });

  it("measures distance in usual spreads", () => {
    expect(spreads(130, { mean: 100, spread: 10 })).toBe(3);
    expect(spreads(null, { mean: 100, spread: 10 })).toBeNull();
    expect(spreads(130, { mean: 100, spread: 0 })).toBeNull();
  });
});

// ------------------------------------------------------------------ audit log
const entries = Array.from({ length: 3 }, (_, i) => ({
  id: 100 - i,
  timestamp: "2026-12-04T09:00:00",
  actor: i === 0 ? "admin" : "21CS087",
  action: i === 0 ? "policy_update" : "login",
  target: "x",
  result: "SUCCESS",
  details: i === 0 ? "accept_threshold 50.0 -> 60.0" : "Session started",
  event_hash: `${i}`.repeat(64),
}));

describe("audit log", () => {
  it("shows the chain check, the entries and pages older", async () => {
    const { calls } = mockApi((url) => {
      if (url === "/admin/audit/verify") return { status: 200, body: { valid: true, status: "VERIFIED_INTACT", total_records: 1284, latest_hash: "9f3c41e7a0b2ffff" } };
      if (url.startsWith("/admin/audit?")) return { status: 200, body: { items: entries, next_before_id: url.includes("before_id") ? null : 98 } };
      if (url.startsWith("/admin/threats")) return { status: 200, body: [] };
      return common(url);
    });
    renderAt("/audit");
    expect(await screen.findByText("Chain intact: 1,284 entries checked")).toBeInTheDocument();
    const table = await screen.findByRole("table");
    expect(within(table).getByText("Policy changed")).toBeInTheDocument();
    expect(within(table).getByText("accept_threshold 50.0 -> 60.0")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Older" }));
    await waitFor(() => expect(calls.some((u) => u.includes("before_id=98"))).toBe(true));
    expect(screen.getByText("Page 2, older entries")).toBeInTheDocument();
  });

  it("filters by event type", async () => {
    const { calls } = mockApi((url) => {
      if (url === "/admin/audit/verify") return { status: 200, body: { valid: true, status: "VERIFIED_INTACT", total_records: 3 } };
      if (url.startsWith("/admin/audit?")) return { status: 200, body: { items: entries, next_before_id: null } };
      if (url.startsWith("/admin/threats")) return { status: 200, body: [] };
      return common(url);
    });
    renderAt("/audit");
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: "Forged timings" }));
    await waitFor(() => expect(calls).toContain("/admin/audit?limit=50&action=implausible_timings"));
  });

  it("warns loudly when the chain is broken", async () => {
    mockApi((url) => {
      if (url === "/admin/audit/verify") return { status: 200, body: { valid: false, status: "HASH_MISMATCH", total_records: 0, record_id: 42, reason: "Recalculated hash mismatch at record 42." } };
      if (url.startsWith("/admin/audit?")) return { status: 200, body: { items: entries, next_before_id: null } };
      if (url.startsWith("/admin/threats")) return { status: 200, body: [] };
      return common(url);
    });
    renderAt("/audit");
    expect(await screen.findByText("Chain broken at entry 42")).toBeInTheDocument();
  });

  it("exports with the PIN in a header", async () => {
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    const pins: (string | null)[] = [];
    mockApi((url, init) => {
      if (url === "/admin/audit/verify") return { status: 200, body: { valid: true, status: "VERIFIED_INTACT", total_records: 3 } };
      if (url.startsWith("/admin/audit?")) return { status: 200, body: { items: entries, next_before_id: null } };
      if (url.startsWith("/admin/audit/export")) {
        pins.push(new Headers(init?.headers).get("X-Admin-PIN"));
        return { status: 200, body: "id,timestamp_utc" };
      }
      if (url.startsWith("/admin/threats")) return { status: 200, body: [] };
      return common(url);
    });
    renderAt("/audit");
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Admin PIN"), "1234");
    await userEvent.click(within(dialog).getByRole("button", { name: "Export CSV" }));
    expect(await screen.findByText("Export downloaded.")).toBeInTheDocument();
    expect(pins).toEqual(["1234"]);
  });
});

// ------------------------------------------------------------------ settings
const policy: Policy = {
  accept_threshold: 50,
  adaptive_threshold: false,
  escalation_windows: 3,
  deescalation_windows: 2,
  max_step_up_failures: 5,
  max_failed_logins: 5,
  login_lockout_minutes: 15,
  session_timeout_minutes: 60,
  enrollment_retention_days: 30,
  trust_log_retention_days: 90,
  updated_by: null,
  updated_at: null,
  limits: {
    accept_threshold: [20, 90],
    escalation_windows: [1, 10],
    deescalation_windows: [1, 10],
    max_step_up_failures: [1, 10],
    max_failed_logins: [3, 20],
    login_lockout_minutes: [1, 1440],
    session_timeout_minutes: [10, 720],
    enrollment_retention_days: [1, 365],
    trust_log_retention_days: [7, 730],
  },
};

describe("settings", () => {
  it("saves only the changed policy values, after the PIN", async () => {
    let saved: Record<string, unknown> | undefined;
    mockApi((url, init) => {
      if (url === "/admin/policy" && init?.method === "PUT") {
        saved = JSON.parse(String(init.body));
        return { status: 200, body: { ...policy, escalation_windows: 2, updated_by: "admin", updated_at: "2026-12-04T10:00:00" } };
      }
      if (url === "/admin/policy") return { status: 200, body: saved ? { ...policy, escalation_windows: 2, updated_by: "admin", updated_at: "2026-12-04T10:00:00" } : policy };
      if (url.startsWith("/admin/threats")) return { status: 200, body: [] };
    });
    renderAt("/settings");
    const field = await screen.findByLabelText(/Low windows before stepping up a state/);
    expect(screen.getByRole("button", { name: "Save policy" })).toBeDisabled();
    await userEvent.clear(field);
    await userEvent.type(field, "2");
    expect(screen.getByText("1 unsaved change")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save policy" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Low windows before stepping up a state: 3 to 2");
    await userEvent.type(within(dialog).getByLabelText("Admin PIN"), "1234");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save policy" }));
    expect(await screen.findByText(/Policy saved/)).toBeInTheDocument();
    expect(saved).toEqual({ admin_pin: "1234", escalation_windows: 2 });
    expect(screen.getByText("No changes")).toBeInTheDocument();
    expect(field).toHaveValue(2);
  });

  it("blocks values outside the allowed range", async () => {
    mockApi((url) => (url === "/admin/policy" ? { status: 200, body: policy } : url.startsWith("/admin/threats") ? { status: 200, body: [] } : undefined));
    renderAt("/settings");
    const field = await screen.findByLabelText(/Wrong passwords before sign-in pauses/);
    await userEvent.clear(field);
    await userEvent.type(field, "1");
    expect(screen.getByText("Fix 1 value outside the allowed range.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save policy" })).toBeDisabled();
  });

  it("lists users and unlocks a locked account", async () => {
    const students: Student[] = [
      { user_id: "21CS112", name: "Meera Shah", has_password: true, enrollment_status: "COMPLETE", baseline_windows: 5, signature_samples: 15, account_locked: true, account_lock_reason: "Scripted typing detected", last_session_at: "2026-12-04T09:00:00" },
      { user_id: "21CS098", name: "Nisha Reddy", has_password: true, enrollment_status: "ENROLLING", baseline_windows: 3, signature_samples: 0, account_locked: false, account_lock_reason: null, last_session_at: null },
    ];
    let unlockedBody: unknown;
    mockApi((url, init) => {
      if (url.startsWith("/admin/students")) return { status: 200, body: students };
      if (url === "/admin/accounts/unlock") {
        unlockedBody = JSON.parse(String(init?.body));
        return { status: 200, body: { status: "success" } };
      }
      if (url.startsWith("/admin/threats")) return { status: 200, body: [] };
      return common(url);
    });
    renderAt("/settings?tab=users");
    expect(await screen.findByText("Baseline 3 of 5")).toBeInTheDocument();
    expect(screen.getByText("Locked for review")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Unlock" }));
    const dialog = screen.getByRole("dialog", { name: "Unlock Meera Shah?" });
    expect(dialog).toHaveTextContent("Scripted typing detected");
    await userEvent.type(within(dialog).getByLabelText("Admin PIN"), "1234");
    await userEvent.click(within(dialog).getByRole("button", { name: "Unlock account" }));
    expect(await screen.findByText("Meera Shah can sign in again.")).toBeInTheDocument();
    expect(unlockedBody).toEqual({ user_id: "21CS112", admin_pin: "1234" });
  });

  it("marks unbuilt features as planned", async () => {
    mockApi((url) => (url.startsWith("/admin/threats") ? { status: 200, body: [] } : common(url)));
    renderAt("/settings?tab=devices");
    expect(screen.getByText("Device records are not built yet")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: /Step-up methods/ }));
    expect(screen.getByText("Authenticator app")).toBeInTheDocument();
    expect(screen.getAllByText("Planned").length).toBeGreaterThanOrEqual(2);
  });
});
