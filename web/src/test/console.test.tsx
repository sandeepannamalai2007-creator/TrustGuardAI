import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { AppRoutes } from "@/App";
import { AuthProvider } from "@/auth";
import { tokenStore } from "@/lib/api";
import { mockApi, overviewFixture } from "./fixtures";

function renderAt(path: string) {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </AuthProvider>,
  );
}

describe("sign-in", () => {
  it("sends signed-out visitors to sign-in", () => {
    renderAt("/");
    expect(screen.getByRole("heading", { name: "Proctor console" })).toBeInTheDocument();
  });

  it("explains a wrong PIN and keeps the visitor signed out", async () => {
    mockApi((url) => (url === "/admin/login" ? { status: 403, body: { detail: "Invalid Admin Security PIN" } } : undefined));
    renderAt("/login");
    await userEvent.type(screen.getByLabelText("Admin PIN"), "0000");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That PIN is wrong");
    expect(tokenStore.get()).toBeNull();
  });

  it("signs in and opens the overview with the token attached", async () => {
    const { fetchMock } = mockApi((url) => {
      if (url === "/admin/login") return { status: 200, body: { access_token: "tok-123" } };
      if (url.startsWith("/admin/overview")) return { status: 200, body: overviewFixture() };
    });
    renderAt("/login");
    await userEvent.type(screen.getByLabelText("Admin PIN"), "1234");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Overview" }, { timeout: 10_000 })).toBeInTheDocument();
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).startsWith("/admin/overview"))).toBe(true));
    const overviewCall = fetchMock.mock.calls.find(([u]) => String(u).startsWith("/admin/overview"))!;
    expect(new Headers(overviewCall[1]?.headers).get("Authorization")).toBe("Bearer tok-123");
  });
});

describe("overview", () => {
  beforeEach(() => tokenStore.set("tok"));

  it("shows the live figures from the API", async () => {
    mockApi((url) => (url.startsWith("/admin/overview") ? { status: 200, body: overviewFixture() } : undefined));
    renderAt("/");
    const figures = await screen.findByRole("region", { name: "Key figures" }, { timeout: 10_000 });
    expect(await within(figures).findByText("78.4", {}, { timeout: 10_000 })).toBeInTheDocument();
    expect(within(figures).getByText("1 still enrolling")).toBeInTheDocument();
    expect(within(figures).getByText("1 suspicious, 0 high risk, 1 locked")).toBeInTheDocument();
    expect(within(figures).getByText("75%")).toBeInTheDocument();
    expect(within(figures).getByRole("link", { name: /Needs review/ })).toHaveAttribute("href", "/threats");
    expect(screen.getAllByText("Locked")).toHaveLength(2); // state list + event badge
    expect(screen.getByText("Step-up failed")).toBeInTheDocument();
    expect(screen.getByText("1,284 entries")).toBeInTheDocument();
  });

  it("says so when nothing has been scored yet instead of drawing an empty chart", async () => {
    const empty = overviewFixture({
      average_trust: null,
      step_ups_passed: 0,
      step_ups_failed: 0,
      trust_trend: overviewFixture().trust_trend.map((b) => ({ ...b, average: null, lowest: null, windows: 0 })),
    });
    mockApi((url) => (url.startsWith("/admin/overview") ? { status: 200, body: empty } : undefined));
    renderAt("/");
    expect(await screen.findByText("No scored typing in this period")).toBeInTheDocument();
    expect(screen.getByText("No step-ups in this period")).toBeInTheDocument();
  });

  it("changes the time range", async () => {
    const { calls } = mockApi((url) => (url.startsWith("/admin/overview") ? { status: 200, body: overviewFixture() } : undefined));
    renderAt("/");
    await screen.findByRole("region", { name: "Key figures" });
    await userEvent.click(screen.getByRole("button", { name: "7 days" }));
    await waitFor(() => expect(calls).toContain("/admin/overview?window_minutes=10080"));
    expect(screen.getByRole("button", { name: "7 days" })).toHaveAttribute("aria-pressed", "true");
  });

  it("shows an error with a retry when the API is down", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));
    renderAt("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("Can't reach the TrustGuard API");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("returns to sign-in when the admin token is rejected", async () => {
    mockApi((url) => (url.startsWith("/admin/overview") ? { status: 401, body: { detail: "Token expired" } } : undefined));
    renderAt("/");
    expect(await screen.findByText("Your admin session ended. Sign in again.")).toBeInTheDocument();
    expect(tokenStore.get()).toBeNull();
  });
});
