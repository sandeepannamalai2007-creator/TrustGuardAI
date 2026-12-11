import { useState } from "react";
import { api, type SessionDetail } from "@/lib/api";
import { PinDialog } from "./PinDialog";
import { Button } from "./ui/button";

type Action = "lock" | "unlock" | "clear-flag" | "unlock-account";

const COPY: Record<Action, { title: string; label: string; done: string; danger?: boolean; description: (d: SessionDetail) => string }> = {
  lock: {
    title: "Lock this session?",
    label: "Lock session",
    done: "Session locked. The student can't sign in again until it is unlocked.",
    danger: true,
    description: (d) => `${d.name} (${d.user_id}) will be stopped at once, and their account locked until an admin unlocks it.`,
  },
  unlock: {
    title: "Unlock this session?",
    label: "Unlock",
    done: "Unlocked. The session is back to Normal and the student can sign in again.",
    description: (d) => `Do this after checking ${d.name}'s identity. The session returns to Normal and the account lock is cleared.`,
  },
  "clear-flag": {
    title: "Clear flag for this session?",
    label: "Clear flag",
    done: "Flag cleared. The session is back to Normal.",
    description: (d) => `Do this after verifying ${d.name}'s identity. The warning/high-risk flag clears and the session returns to Normal.`,
  },
  "unlock-account": {
    title: "Unlock this account?",
    label: "Unlock account",
    done: "Account unlocked. The student can sign in again.",
    description: (d) => `Do this after checking ${d.name}'s identity. They can then sign in again.`,
  },
};

/** Lock or unlock, each confirmed with the admin PIN. Calls onChanged after success. */
export function SessionActions({ detail, onChanged, showNotice = true }: { detail: SessionDetail; onChanged: (message: string) => void; showNotice?: boolean }) {
  const [open, setOpen] = useState<Action>();
  const [notice, setNotice] = useState<string>();
  const sid = detail.session_id;

  const available: Action[] = [];
  if (sid && detail.active && detail.security_state !== "LOCKED") available.push("lock");
  if (sid && detail.active && detail.security_state !== "NORMAL" && detail.security_state !== "LOCKED") available.push("clear-flag");
  if (sid && detail.security_state === "LOCKED" && detail.active) available.push("unlock");
  else if (detail.account_locked) available.push("unlock-account");

  async function run(action: Action, pin: string) {
    if (action === "lock") return api.lockSession(sid!, pin);
    // "Clear flag" and "Unlock" both reset the session server-side (POST /session/override/unlock).
    if (action === "unlock" || action === "clear-flag") return api.unlockSession(sid!, pin);
    return api.unlockAccount(detail.user_id, pin);
  }

  if (available.length === 0 && !(notice && showNotice)) return null;
  return (
    <div className="flex flex-col gap-2.5">
      {available.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {available.map((a) => (
            <Button key={a} variant={COPY[a].danger ? "danger" : "primary"} onClick={() => setOpen(a)}>
              {COPY[a].label}
            </Button>
          ))}
        </div>
      )}
      {notice && showNotice && (
        <p role="status" className="m-0 text-[13px] text-normal-fg">
          {notice}
        </p>
      )}
      {open && (
        <PinDialog
          title={COPY[open].title}
          description={COPY[open].description(detail)}
          confirmLabel={COPY[open].label}
          danger={COPY[open].danger}
          onConfirm={(pin) => run(open, pin)}
          onClose={() => setOpen(undefined)}
          onDone={() => {
            setNotice(COPY[open].done);
            setOpen(undefined);
            onChanged(`${detail.name}: ${COPY[open].done}`);
          }}
        />
      )}
    </div>
  );
}
