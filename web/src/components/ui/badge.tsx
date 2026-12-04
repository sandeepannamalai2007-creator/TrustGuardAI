import type { HTMLAttributes } from "react";
import { cn } from "@/lib/cn";
import type { Tone } from "@/lib/format";

const TONES: Record<Tone, string> = {
  normal: "bg-normal-bg text-normal-fg",
  suspicious: "bg-suspicious-bg text-suspicious-fg",
  high: "bg-high-bg text-high-fg",
  locked: "bg-locked-bg text-locked-fg",
  info: "bg-signal-soft text-[#b7ceff]",
  neutral: "bg-hairline text-[#c9cfda]",
};

export function Badge({ tone = "neutral", className, ...props }: HTMLAttributes<HTMLSpanElement> & { tone?: Tone }) {
  return (
    <span
      className={cn("inline-flex items-center gap-1.5 whitespace-nowrap rounded-badge px-2 py-0.5 text-xs font-medium", TONES[tone], className)}
      {...props}
    />
  );
}
