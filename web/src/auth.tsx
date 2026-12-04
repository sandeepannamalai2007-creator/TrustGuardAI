import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setUnauthorizedHandler, tokenStore } from "@/lib/api";

interface AuthValue {
  signedIn: boolean;
  notice: string | undefined;           // why the user was sent back to sign-in
  signIn: (adminPin: string) => Promise<void>;
  signOut: (notice?: string) => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [signedIn, setSignedIn] = useState(() => Boolean(tokenStore.get()));
  const [notice, setNotice] = useState<string>();

  const signOut = useCallback((why?: string) => {
    tokenStore.clear();
    setSignedIn(false);
    setNotice(why);
  }, []);

  const signIn = useCallback(async (adminPin: string) => {
    const { access_token } = await api.adminLogin(adminPin);
    tokenStore.set(access_token);
    setNotice(undefined);
    setSignedIn(true);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => signOut("Your admin session ended. Sign in again."));
  }, [signOut]);

  const value = useMemo(() => ({ signedIn, notice, signIn, signOut }), [signedIn, notice, signIn, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
