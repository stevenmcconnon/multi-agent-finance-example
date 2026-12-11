// The product name and its mark (an accent tile with ledger lines and a tick), used by the header and sign-in.
export const PRODUCT = "Ledger Desk";

export function Mark({ className = "h-7 w-7" }: { className?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 28 28" className={`shrink-0 ${className}`}>
      <rect width="28" height="28" rx="7" fill="var(--accent)" />
      <path d="M8 9h12M8 14h7M8 19h5" stroke="var(--on-accent)" strokeWidth="2" strokeLinecap="round" />
      <path d="m16.5 18.5 2 2 4-4.5" stroke="var(--on-accent)" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
