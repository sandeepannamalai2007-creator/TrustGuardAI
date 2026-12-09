import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { ApiError } from "@/lib/api";
import { Button } from "./ui/button";
import { Input } from "./ui/input";

interface Props {
  title: string;
  description: string;
  confirmLabel: string;
  danger?: boolean;
  onConfirm: (adminPin: string) => Promise<unknown>;
  onClose: () => void;
  onDone: (result?: unknown) => void;
}

/**
 * Asks for the admin PIN before an action. The PIN is held only while the dialog is
 * open and sent with that one request; the server checks it and audit-logs failures.
 */
export function PinDialog({ title, description, confirmLabel, danger, onConfirm, onClose, onDone }: Props) {
  const [pin, setPin] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const titleId = useId();
  const descId = useId();
  const returnFocus = useRef<HTMLElement | null>(null);

  useEffect(() => {
    returnFocus.current = document.activeElement as HTMLElement | null;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      returnFocus.current?.focus?.();
    };
  }, [busy, onClose]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!pin) return setError("Enter the admin PIN.");
    setBusy(true);
    setError(undefined);
    try {
      const result = await onConfirm(pin);
      onDone(result);
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      setError(status === 403 ? "That PIN is wrong. The attempt is recorded in the audit log." : (err as Error).message);
      setPin("");
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[rgba(8,10,14,0.65)] p-6" onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <div role="dialog" aria-modal="true" aria-labelledby={titleId} aria-describedby={descId} className="flex w-full max-w-md flex-col gap-5 rounded-dialog border border-line-strong bg-surface p-6 shadow-[0_24px_60px_rgba(0,0,0,0.5)]">
        <div className="flex flex-col gap-2">
          <h2 id={titleId} className="text-lg font-semibold">
            {title}
          </h2>
          <p id={descId} className="leading-relaxed text-fg-muted">
            {description}
          </p>
        </div>
        <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
          <label className="flex flex-col gap-1.5 text-[13px] font-medium">
            Admin PIN
            <Input type="password" inputMode="numeric" autoComplete="off" autoFocus value={pin} invalid={Boolean(error)} onChange={(e) => setPin(e.target.value)} />
          </label>
          {error && (
            <p role="alert" className="text-[13px] text-locked-fg">
              {error}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Button type="submit" variant={danger ? "danger" : "primary"} disabled={busy}>
              {busy ? "Working…" : confirmLabel}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
