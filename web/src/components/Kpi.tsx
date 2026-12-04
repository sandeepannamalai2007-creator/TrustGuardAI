import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { cn } from "@/lib/cn";

interface Props {
  label: string;
  value: ReactNode;
  note: ReactNode;
  to?: string;
  attention?: boolean;
}

export function Kpi({ label, value, note, to, attention }: Props) {
  const body = (
    <>
      <span className={cn("text-[13px]", attention ? "text-[#e9c887]" : "text-fg-muted")}>{label}</span>
      <span className={cn("text-[30px] font-semibold tracking-tight tabular-nums", attention && "text-suspicious")}>{value}</span>
      <span className={cn("text-xs", attention ? "text-[#e9c887]" : "text-fg-muted")}>{note}</span>
    </>
  );
  const cls = cn(
    "flex flex-col gap-2 rounded-panel border px-[18px] py-4",
    attention ? "border-[#4a3a1a] bg-[#1a1710]" : "border-line bg-surface",
    to && "transition-colors hover:border-line-strong",
  );
  return to ? (
    <Link to={to} className={cls}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}
