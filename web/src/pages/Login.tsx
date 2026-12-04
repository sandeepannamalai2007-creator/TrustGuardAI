import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "@/auth";
import { LogoMark } from "@/components/Logo";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api";

export function Login() {
  const { signedIn, signIn, notice } = useAuth();
  const [pin, setPin] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  if (signedIn) return <Navigate to="/" replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!pin) {
      setError("Enter the admin PIN.");
      return;
    }
    setBusy(true);
    setError(undefined);
    try {
      await signIn(pin);
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      setError(
        status === 403
          ? "That PIN is wrong. Failed attempts are recorded in the audit log."
          : status === 429
            ? "Too many attempts. Wait a minute, then try again."
            : (err as Error).message,
      );
      setPin("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center px-6 py-10">
      <div className="flex w-full max-w-sm flex-col gap-7">
        <div className="flex items-center gap-2.5">
          <LogoMark size={30} />
          <span className="text-base font-semibold">TrustGuard</span>
        </div>
        <div className="flex flex-col gap-2">
          <h1 className="text-2xl font-semibold tracking-tight">Proctor console</h1>
          <p className="leading-relaxed text-fg-muted">
            See every student's live trust score, review flagged sessions, and manage the security policy.
          </p>
        </div>
        {notice && (
          <p role="status" className="rounded-control border border-[#4a3a1a] bg-suspicious-bg px-3 py-2.5 text-[13px] text-[#e9c887]">
            {notice}
          </p>
        )}
        <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
          <label className="flex flex-col gap-1.5 text-[13px] font-medium">
            Admin PIN
            <Input
              type="password"
              inputMode="numeric"
              autoComplete="current-password"
              autoFocus
              value={pin}
              invalid={Boolean(error)}
              aria-describedby={error ? "pin-error" : undefined}
              onChange={(e) => setPin(e.target.value)}
            />
          </label>
          {error && (
            <p id="pin-error" role="alert" className="text-[13px] text-locked-fg">
              {error}
            </p>
          )}
          <Button type="submit" variant="primary" className="h-11" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"}
          </Button>
        </form>
        <p className="border-t border-hairline pt-5 text-[13px] text-fg-subtle">
          Students sign in from the exam page, not here.{" "}
          <a href="/app/" className="text-[#8fb3ff] hover:text-[#b7ceff]">
            Open the student app
          </a>
        </p>
      </div>
    </main>
  );
}
