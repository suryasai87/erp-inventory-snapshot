/** App mark: an inventory cube (blue faces) inside the Databricks lava outline. */
export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="hsl(var(--db-lava) / 0.12)" />
      <path d="M7 11.5 16 7l9 4.5v9L16 25l-9-4.5Z" fill="none" stroke="hsl(var(--db-lava))" strokeWidth="2.2" strokeLinejoin="round" />
      <path d="M7 11.5 16 16l9-4.5M16 16v9" fill="none" stroke="hsl(var(--primary-strong))" strokeWidth="2.2" strokeLinejoin="round" />
    </svg>
  );
}
