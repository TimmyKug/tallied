export function LogoMark({ className = "size-8" }: { className?: string }) {
  return (
    <svg viewBox="0 0 64 64" className={className} aria-hidden>
      <rect width="64" height="64" rx="16" className="fill-ink" />
      <g strokeWidth="5" strokeLinecap="round">
        <path d="M18 18v28M27 18v28M36 18v28M45 18v28" className="stroke-accent" />
        <path d="M13 40 51 24" className="stroke-bg" />
      </g>
    </svg>
  );
}

export function Logo({ small }: { small?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <LogoMark className={small ? "size-7" : "size-8"} />
      <span className={small ? "font-display text-2xl leading-none" : "font-display text-[28px] leading-none"}>Tallied</span>
    </span>
  );
}
