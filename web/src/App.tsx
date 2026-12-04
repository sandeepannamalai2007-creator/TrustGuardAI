import { lazy, Suspense, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "@/auth";
import { Shell } from "@/components/Shell";
import { Login } from "@/pages/Login";
import { Skeleton } from "@/components/ui/skeleton";

// Charts are heavy: load them after sign-in, not on the sign-in page.
const Overview = lazy(() => import("@/pages/Overview").then((m) => ({ default: m.Overview })));
const Sessions = lazy(() => import("@/pages/Sessions").then((m) => ({ default: m.Sessions })));
const Threats = lazy(() => import("@/pages/Threats").then((m) => ({ default: m.Threats })));
const Behavior = lazy(() => import("@/pages/Behavior").then((m) => ({ default: m.Behavior })));
const AuditLog = lazy(() => import("@/pages/AuditLog").then((m) => ({ default: m.AuditLog })));
const Settings = lazy(() => import("@/pages/Settings").then((m) => ({ default: m.Settings })));

const page = (el: ReactNode) => <Suspense fallback={<Skeleton className="h-96 rounded-panel" />}>{el}</Suspense>;

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<Shell />}>
        <Route index element={page(<Overview />)} />
        <Route path="sessions" element={page(<Sessions />)} />
        <Route path="threats" element={page(<Threats />)} />
        <Route path="behavior" element={page(<Behavior />)} />
        <Route path="audit" element={page(<AuditLog />)} />
        <Route path="settings" element={page(<Settings />)} />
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
