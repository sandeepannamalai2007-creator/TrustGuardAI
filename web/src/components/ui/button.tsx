import { forwardRef, type ButtonHTMLAttributes } from "react";
import { cn } from "@/lib/cn";

const VARIANTS = {
  primary: "bg-signal text-ground font-semibold hover:bg-[#86abff]",
  secondary: "border border-line-strong bg-raised text-fg font-medium hover:bg-[#222839]",
  danger: "border border-[#5a2a2e] bg-locked-bg text-locked-fg font-medium hover:bg-[#341a1d]",
  ghost: "text-fg-muted hover:bg-raised hover:text-fg",
} as const;

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: keyof typeof VARIANTS;
  size?: "sm" | "md";
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "secondary", size = "md", type = "button", ...props }, ref) => (
    <button
      ref={ref}
      type={type}
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-control text-[13px] transition-colors",
        "disabled:cursor-not-allowed disabled:border-transparent disabled:bg-[#252c3d] disabled:text-fg-subtle",
        size === "md" ? "h-9 px-3.5" : "h-8 px-3",
        VARIANTS[variant],
        className,
      )}
      {...props}
    />
  ),
);
Button.displayName = "Button";
