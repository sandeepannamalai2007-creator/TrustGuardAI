/** Placeholder for screens that are designed but not built in the console yet. */
export function NotBuiltYet({ title, what }: { title: string; what: string }) {
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      <div className="flex flex-col items-center gap-2 rounded-panel border border-dashed border-line-strong px-8 py-14 text-center">
        <p className="m-0 text-base font-semibold">This screen is next</p>
        <p className="m-0 max-w-md leading-relaxed text-fg-muted">{what}</p>
        <a href="/app/" className="mt-2 text-[13px] text-[#8fb3ff] hover:text-[#b7ceff]">
          Use the current app meanwhile
        </a>
      </div>
    </div>
  );
}
