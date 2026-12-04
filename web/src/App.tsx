import { lazy, Suspense } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "@/auth";
import { Shell } from "@/components/Shell";
import { Login } from "@/pages/Login";
import { NotBuiltYet } from "@/pages/NotBuiltYet";
import { Skeleton } from "@/components/ui/skeleton";

// Charts are heavy: load them after sign-in, not on the sign-in page.
const Overview = lazy(() => import("@/pages/Overview").then((m) => ({ default: m.Overview })));

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<Shell />}>
        <Route
          index
          element={
            <Suspense fallback={<Skeleton className="h-96 rounded-panel" />}>
              <Overview />
            </Suspense>
          }
        />
        <Route path="sessions" element={<NotBuiltYet title="Sessions" what="Every student currently writing, with live trust, filters and a detail view." />} />
        <Route path="threats" element={<NotBuiltYet title="Threats" what="Flagged sessions with the reasons, the typing comparison and the actions to take." />} />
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
