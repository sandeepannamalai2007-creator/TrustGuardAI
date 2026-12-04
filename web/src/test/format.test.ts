import { actionLabel, actionTone, parseUtc, secondsAgo } from "@/lib/format";

describe("format helpers", () => {
  it("reads the API's naive timestamps as UTC", () => {
    expect(parseUtc("2026-12-04T10:00:00").toISOString()).toBe("2026-12-04T10:00:00.000Z");
    expect(parseUtc("2026-12-04T10:00:00Z").toISOString()).toBe("2026-12-04T10:00:00.000Z");
  });

  it("names audit actions in plain words", () => {
    expect(actionLabel("login", "FAILURE")).toBe("Sign-in failed");
    expect(actionLabel("implausible_timings", "FAILURE")).toBe("Forged timings");
    expect(actionLabel("brand_new_action", "SUCCESS")).toBe("brand new action");
    expect(actionTone("session_lock", "SUCCESS")).toBe("locked");
    expect(actionTone("step_up_success", "SUCCESS")).toBe("normal");
  });

  it("describes elapsed time", () => {
    const now = new Date("2026-12-04T10:00:00Z");
    expect(secondsAgo(new Date("2026-12-04T09:59:55Z"), now)).toBe("5 s ago");
    expect(secondsAgo(new Date("2026-12-04T09:57:00Z"), now)).toBe("3 min ago");
  });
});
