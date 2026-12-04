/** Trust score as a number plus a bar; below the threshold the bar turns amber. */
export function TrustBar({ value, threshold }: { value: number | null; threshold: number }) {
  if (value === null) return <span className="text-fg-subtle">–</span>;
  const low = value < threshold;
  return (
    <span className="flex items-center gap-2.5">
      <span className="w-8 font-medium tabular-nums">{Math.round(value)}</span>
      <span className="h-1 min-w-12 flex-1 overflow-hidden rounded-full bg-line" aria-hidden="true">
        <span className="block h-full rounded-full" style={{ width: `${Math.max(2, Math.min(100, value))}%`, background: low ? "#F2B33D" : "#6E9BFF" }} />
      </span>
    </span>
  );
}
