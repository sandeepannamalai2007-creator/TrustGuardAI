import { Activity, FileText, Keyboard, LayoutDashboard, LogOut, Monitor, SlidersHorizontal, type LucideIcon } from "lucide-react";
import { NavLink } from "react-router-dom";
import { useAuth } from "@/auth";
import { api } from "@/lib/api";
import { usePoll } from "@/lib/usePoll";
import { cn } from "@/lib/cn";
import { LogoMark } from "./Logo";

interface Item {
  to: string;
  label: string;
  icon: LucideIcon;
}

const GROUPS: { label: string; items: Item[] }[] = [
  {
    label: "Monitor",
    items: [
      { to: "/", label: "Overview", icon: LayoutDashboard },
      { to: "/sessions", label: "Sessions", icon: Monitor },
      { to: "/threats", label: "Threats", icon: Activity },
      { to: "/behavior", label: "Behavior", icon: Keyboard },
    ],
  },
  {
    label: "Govern",
    items: [
      { to: "/audit", label: "Audit log", icon: FileText },
      { to: "/settings", label: "Settings", icon: SlidersHorizontal },
    ],
  },
];

export function Sidebar() {
  const { signOut } = useAuth();
  // Flagged sessions in the last 24 h, shown as a badge on Threats.
  const flagged = usePoll((signal) => api.threats(24, signal), 10_000).data?.length ?? 0;
  return (
    <nav aria-label="Main" className="flex w-full flex-col gap-7 px-3.5 py-5 md:sticky md:top-0 md:h-screen md:w-60 md:shrink-0">
      <div className="flex items-center gap-2.5 px-2">
        <LogoMark />
        <span className="text-[15px] font-semibold tracking-tight">TrustGuard</span>
      </div>
      <div className="flex flex-wrap gap-x-6 gap-y-6 md:flex-col md:gap-7">
        {GROUPS.map((group) => (
          <div key={group.label} className="flex flex-col gap-0.5">
            <span className="px-2.5 pb-1.5 text-xs text-fg-subtle">{group.label}</span>
            {group.items.map(({ to, label, icon: Icon }) => (
              <NavLink
                key={to}
                to={to}
                end={to === "/"}
                className={({ isActive }) =>
                  cn(
                    "flex items-center gap-2.5 rounded-control px-2.5 py-2 text-sm transition-colors",
                    isActive ? "bg-[#1b2233] font-medium text-fg" : "text-fg-muted hover:bg-[#171c27] hover:text-fg",
                  )
                }
              >
                <Icon size={18} strokeWidth={1.8} aria-hidden="true" />
                {label}
                {to === "/threats" && flagged > 0 && (
                  <span className="ml-auto rounded-full bg-suspicious px-[7px] text-xs font-semibold text-ground" aria-label={`${flagged} flagged`}>
                    {flagged}
                  </span>
                )}
              </NavLink>
            ))}
          </div>
        ))}
      </div>
      <div className="mt-auto flex items-center gap-2.5 px-2">
        <span className="flex size-8 items-center justify-center rounded-full bg-raised text-xs font-semibold text-fg-muted">PA</span>
        <span className="mr-auto flex flex-col">
          <span className="text-[13px] font-medium">Proctor admin</span>
          <span className="text-xs text-fg-subtle">Signed in</span>
        </span>
        <button
          type="button"
          onClick={() => signOut()}
          aria-label="Sign out"
          className="rounded-control p-2 text-fg-muted hover:bg-raised hover:text-fg"
        >
          <LogOut size={16} aria-hidden="true" />
        </button>
      </div>
    </nav>
  );
}
