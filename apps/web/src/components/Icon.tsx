// The app's few line icons, inline SVG paths on a 20-unit grid (no icon library). Decorative: always aria-hidden.
const ICON = {
  check: "M4 10.5 8 14.5 16 6",
  shield: "M10 2.5 16 5v5c0 3.6-2.6 6.5-6 7.5-3.4-1-6-3.9-6-7.5V5l6-2.5Z",
  info: "M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm0-9v5m0-8h.01",
  alert: "M10 3 18 17H2L10 3Zm0 5v4m0 3h.01",
  chat: "M3.5 5.5A2 2 0 0 1 5.5 3.5h9a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H9l-4 3v-3h0a1.5 1.5 0 0 1-1.5-1.5v-6.5Z",
  docs: "M6 2.5h5.5L15 6v11a.5.5 0 0 1-.5.5h-8.5A1.5 1.5 0 0 1 4.5 16V4A1.5 1.5 0 0 1 6 2.5Zm5 0V6.5h4M7.5 10h5m-5 3h5",
  ledger: "M3.5 4.5h13v11h-13zM3.5 8h13M8 8v7.5",
  calendar: "M4 5h12v11.5H4zM4 8.5h12M7.5 3v3.5m5-3.5v3.5",
  home: "M3 9.5 10 3.5l7 6M5 8.5V16.5h10V8.5",
  arrow: "M4 10h12m-4.5-4.5L16 10l-4.5 4.5",
  chevron: "M6 8l4 4 4-4",
  external: "M8 4H4.5v11.5H16V12m-4.5-8.5H16V8m0-4.5L9 10.5",
  replay: "M4 10a6 6 0 1 0 2-4.5M4 3.5V6.5h3",
  person: "M10 10a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm-6 7a6 6 0 0 1 12 0",
  plus: "M10 4.5v11M4.5 10h11",
  code: "M7 6 3 10l4 4m6-8 4 4-4 4",
} as const;
export type IconName = keyof typeof ICON;

export default function Icon({ name, className = "h-4 w-4" }: { name: IconName; className?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" className={`shrink-0 ${className}`}>
      <path d={ICON[name]} />
    </svg>
  );
}
