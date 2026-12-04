export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 28 28" aria-hidden="true">
      <rect width="28" height="28" rx="7" fill="#1B2030" />
      <rect x="6" y="12" width="3" height="10" rx="1.5" fill="#6E9BFF" />
      <rect x="11" y="7" width="3" height="15" rx="1.5" fill="#3FD0E0" />
      <rect x="16" y="14" width="3" height="8" rx="1.5" fill="#6E9BFF" />
      <rect x="21" y="10" width="3" height="12" rx="1.5" fill="#3FD0E0" />
    </svg>
  );
}
