import { forwardRef, type InputHTMLAttributes } from "react";
import { cn } from "@/lib/cn";

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean }>(
  ({ className, invalid, ...props }, ref) => (
    <input
      ref={ref}
      aria-invalid={invalid || undefined}
      className={cn(
        "h-10 w-full rounded-control border bg-inset px-3 text-sm text-fg placeholder:text-fg-subtle",
        invalid ? "border-locked" : "border-line-strong focus:border-signal",
        className,
      )}
      {...props}
    />
  ),
);
Input.displayName = "Input";
