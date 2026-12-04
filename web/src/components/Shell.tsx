import { Navigate, Outlet } from "react-router-dom";
import { useAuth } from "@/auth";
import { Sidebar } from "./Sidebar";

/** Signed-in layout: sidebar plus page. The sidebar stacks above the page on narrow screens. */
export function Shell() {
  const { signedIn } = useAuth();
  if (!signedIn) return <Navigate to="/login" replace />;
  return (
    <div className="flex min-h-screen flex-col md:flex-row">
      <Sidebar />
      <main className="min-w-0 flex-1 px-5 pt-6 pb-10 md:px-8 md:pt-7">
        <div className="mx-auto max-w-[1240px]">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
