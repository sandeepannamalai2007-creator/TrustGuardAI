import { lazy, Suspense, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "@/auth";
import { Shell } from "@/components/Shell";
import { Login } from "@/pages/Login";
import { NotBuiltYet } from "@/pages/NotBuiltYet";
import { Skeleton } from "@/components/ui/skeleton";

// Charts are heavy: load them after sign-in, not on the sign-in page.
const Overview = lazy(() => import("@/pages/Overview").then((m) => ({ default: m.Overview })));
const Sessions = lazy(() => import("@/pages/Sessions").then((m) => ({ default: m.Sessions })));
const Threats = lazy(() => import("@/pages/Threats").then((m) => ({ default: m.Threats })));

const page = (el: ReactNode) => <Suspense fallback={<Skeleton className="h-96 rounded-panel" />}>{el}</Suspense>;

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<Shell />}>
        <Route index element={page(<Overview />)} />
        <Route path="sessions" element={page(<Sessions />)} />
        <Route path="threats" element={page(<Threats />)} />
        <Route path="behavior" element={<NotBuiltYet title="Behavior" what="One student's typing compared with their enrolled profile, window by window." />} />
        <Route path="audit" element={<NotBuiltYet title="Audit log" what="Every sign-in, trust change and admin action, searchable, with the hash chain check." />} />
        <Route path="settings" element={<NotBuiltYet title="Settings" what="The security policy, users and step-up methods." />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter basename="/console">
        <AppRoutes />
      </BrowserRouter>
    </AuthProvider>
  );
}
