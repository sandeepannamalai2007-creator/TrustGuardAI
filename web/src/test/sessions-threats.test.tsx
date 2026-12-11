import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { AppRoutes } from "@/App";
import { AuthProvider } from "@/auth";
import { tokenStore } from "@/lib/api";
import { describeReason } from "@/lib/format";
import { common, detailFixture, meera, mockApi, ravi, sessionFixture, threatOf } from "./fixtures";

const asha = sessionFixture();

function renderAt(path: string) {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </AuthProvider>,
  );
}

function api(extra: (url: string, init?: RequestInit) => { status: number; body: unknown } | undefined = () => undefined) {
  return mockApi((url, init) => {
    const own = extra(url, init);
    if (own) return own;
    if (url.startsWith("/admin/sessions?")) return { status: 200, body: [asha, ravi, meera] };
    if (url.startsWith("/admin/sessions/")) {
      const id = decodeURIComponent(url.split("/").pop()!);
      const s = [asha, ravi, meera].find((x) => x.session_id === id)!;
      return { status: 200, body: detailFixture(s) };
    }
    if (url.startsWith("/admin/threats")) return { status: 200, body: [threatOf(meera, "critical"), threatOf(ravi, "high")] };
    return common(url);
  });
}

beforeEach(() => tokenStore.set("tok"));

describe("sessions", () => {
  it("lists sessions riskiest first, with counts per state", async () => {
    api();
    renderAt("/sessions");
    const table = await screen.findByRole("table", {}, { timeout: 10_000 });
    const names = within(table).getAllByRole("button").map((b) => b.textContent);
    expect(names[0]).toContain("Meera Shah");
    expect(names[1]).toContain("Ravi Kumar");
    expect(names[2]).toContain("Asha Rao");
    expect(screen.getByRole("button", { name: /^All \(3\)$/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^High risk \(1\)$/ })).toBeInTheDocument();
  });

  it("filters by state and by search", async () => {
    api();
    renderAt("/sessions");
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: /^Locked \(1\)$/ }));
    expect(within(screen.getByRole("table")).getAllByRole("button")).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: /^All \(3\)$/ }));
    await userEvent.type(screen.getByLabelText("Search sessions"), "21CS087");
    const rows = within(screen.getByRole("table")).getAllByRole("button");
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveTextContent("Ravi Kumar");
    await userEvent.clear(screen.getByLabelText("Search sessions"));
    await userEvent.type(screen.getByLabelText("Search sessions"), "nobody");
    expect(screen.getByText("No sessions match")).toBeInTheDocument();
  });

  it("opens a session's detail with plain-language reasons", async () => {
    api();
    renderAt("/sessions");
    await userEvent.click(await screen.findByRole("button", { name: /Ravi Kumar/ }));
    const panel = await screen.findByRole("region", { name: "Selected session" });
    expect(within(panel).getByText(/Gaps between keys are longer than usual: 224 ms against a baseline of 113 ms/)).toBeInTheDocument();
    expect(within(panel).getByRole("link", { name: "Open in Threats" })).toHaveAttribute("href", `/threats?session=${ravi.session_id}`);
  });

  it("locks a session after the admin PIN is confirmed; a wrong PIN keeps you signed in", async () => {
    const posts: { url: string; body: Record<string, string> }[] = [];
    api((url, init) => {
      if (url === "/session/override/lock") {
        const body = JSON.parse(String(init?.body));
        posts.push({ url, body });
        return body.admin_pin === "1234" ? { status: 200, body: { status: "locked" } } : { status: 403, body: { detail: "Invalid Admin Security PIN" } };
      }
    });
    renderAt(`/sessions?session=${ravi.session_id}`);
    const panel = await screen.findByRole("region", { name: "Selected session" });
    await userEvent.click(within(panel).getByRole("button", { name: "Lock session" }));
    const dialog = screen.getByRole("dialog", { name: "Lock this session?" });
    await userEvent.type(within(dialog).getByLabelText("Admin PIN"), "9999");
    await userEvent.click(within(dialog).getByRole("button", { name: "Lock session" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("That PIN is wrong");
    expect(tokenStore.get()).toBe("tok");

    await userEvent.type(within(dialog).getByLabelText("Admin PIN"), "1234");
    await userEvent.click(within(dialog).getByRole("button", { name: "Lock session" }));
    expect(await screen.findByText(/Session locked\. The student can't sign in again/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(posts.at(-1)?.body).toEqual({ session_id: ravi.session_id, admin_pin: "1234" });
  });

  it("clears a flagged session through the session unlock endpoint, not the account one", async () => {
    const posts: { url: string; body: Record<string, string> }[] = [];
    api((url, init) => {
      if (url.startsWith("/session/override/") || url.startsWith("/admin/accounts/")) {
        posts.push({ url, body: JSON.parse(String(init?.body ?? "{}")) });
        if (url === "/session/override/unlock") return { status: 200, body: { status: "unlocked" } };
        return { status: 404, body: { detail: "Not Found" } };
      }
    });
    renderAt(`/sessions?session=${ravi.session_id}`);
    const panel = await screen.findByRole("region", { name: "Selected session" });
    await userEvent.click(within(panel).getByRole("button", { name: "Clear flag" }));
    const dialog = screen.getByRole("dialog", { name: "Clear flag for this session?" });
    await userEvent.type(within(dialog).getByLabelText("Admin PIN"), "1234");
    await userEvent.click(within(dialog).getByRole("button", { name: "Clear flag" }));
    expect(await screen.findByText("Flag cleared. The session is back to Normal.")).toBeInTheDocument();
    expect(posts).toEqual([{ url: "/session/override/unlock", body: { session_id: ravi.session_id, admin_pin: "1234" } }]);
  });

  it("explains an empty list", async () => {
    mockApi((url) => (url.startsWith("/admin/sessions?") ? { status: 200, body: [] } : url.startsWith("/admin/threats") ? { status: 200, body: [] } : common(url)));
    renderAt("/sessions");
    expect(await screen.findByText("Nobody is writing right now")).toBeInTheDocument();
  });
});

describe("threats", () => {
  it("selects the most severe threat and shows why, what to do, and the actions", async () => {
    api();
    renderAt("/threats");
    const detail = await screen.findByRole("region", { name: "Threat detail" });
    expect(within(detail).getByRole("heading", { level: 2 })).toHaveTextContent("Meera Shah: session locked, waiting for review");
    expect(within(detail).getByText("Key hold and gap times barely vary: scripted typing.")).toBeInTheDocument();
    expect(within(detail).getByText(/Check the student's identity in person/)).toBeInTheDocument();
    expect(await within(detail).findByText(/Account locked: Scripted typing detected/)).toBeInTheDocument();
    expect(await within(detail).findByRole("button", { name: "Unlock" })).toBeInTheDocument();
  });

  it("keeps the success message after an unlocked session leaves the list", async () => {
    let unlocked = false;
    mockApi((url, init) => {
      if (url === "/session/override/unlock") {
        unlocked = JSON.parse(String(init?.body)).admin_pin === "1234";
        return unlocked ? { status: 200, body: { status: "success" } } : { status: 403, body: { detail: "Invalid Admin Security PIN" } };
      }
      if (url.startsWith("/admin/threats")) return { status: 200, body: unlocked ? [threatOf(ravi, "high")] : [threatOf(meera, "critical"), threatOf(ravi, "high")] };
      if (url.startsWith("/admin/sessions/")) {
        const id = decodeURIComponent(url.split("/").pop()!);
        return { status: 200, body: detailFixture([ravi, meera].find((x) => x.session_id === id)!) };
      }
      return common(url);
    });
    renderAt("/threats");
    const detail = await screen.findByRole("region", { name: "Threat detail" });
    await userEvent.click(await within(detail).findByRole("button", { name: "Unlock" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Admin PIN"), "1234");
    await userEvent.click(within(dialog).getByRole("button", { name: "Unlock" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Meera Shah: Unlocked.");
    await waitFor(() => expect(screen.getByRole("region", { name: "Threat detail" })).toHaveTextContent("Ravi Kumar"));
  });

  it("switches to another threat", async () => {
    api();
    renderAt("/threats");
    await screen.findByRole("region", { name: "Threat detail" });
    await userEvent.click(screen.getByRole("button", { name: /Ravi Kumar/ }));
    const detail = screen.getByRole("region", { name: "Threat detail" });
    await waitFor(() => expect(within(detail).getByRole("heading", { level: 2 })).toHaveTextContent("Ravi Kumar: typing no longer matches their profile"));
    expect(within(detail).getByText(/Ask an invigilator to check the student's ID/)).toBeInTheDocument();
    expect(within(detail).getByRole("button", { name: "Clear flag" })).toBeInTheDocument();
  });

  it("says when nothing is flagged", async () => {
    mockApi((url) => (url.startsWith("/admin/threats") ? { status: 200, body: [] } : common(url)));
    renderAt("/threats");
    expect(await screen.findByText("No flagged sessions")).toBeInTheDocument();
  });

  it("shows the flagged count on the sidebar", async () => {
    api();
    renderAt("/sessions");
    expect(await screen.findByLabelText("2 flagged")).toBeInTheDocument();
  });
});

describe("reason wording", () => {
  it("turns verifier output into a sentence", () => {
    const r = describeReason("Most different from your baseline -> typing_speed_cps: 3.1 vs baseline 4.8 (2.2x typical variation)");
    expect(r.text).toBe("Typing is slower than usual: 3.1 keys/s against a baseline of 4.8 keys/s.");
    expect(r.spread).toBe(2.2);
    expect(describeReason("Something else entirely").text).toBe("Something else entirely");
  });
});
