import type { Tone } from "@/lib/close";
import type { HintKey } from "@/lib/hints";
import { PassiveHint, TermHint } from "./Hint";

// The semantic tokens from index.css: blocked, attention, good, info, plain.
const TONE: Record<Tone, string> = {
  red: "bg-bad-soft text-bad ring-bad/25",
  amber: "bg-warn-soft text-warn ring-warn/25",
  green: "bg-good-soft text-good ring-good/25",
  blue: "bg-info-soft text-info ring-info/25",
  neutral: "bg-surface-muted text-fg-muted ring-rule",
};

/** A short status in colour AND words; `hint` explains it on hover or focus (`passive`: hover only, for a chip inside a button). */
export default function Chip({ tone, children, className = "", hint = null, passive }: { tone: Tone; children: React.ReactNode; className?: string; hint?: HintKey | null; passive?: boolean }) {
  const chip = <span className={`inline-block max-w-full break-words rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${TONE[tone]} ${className}`}>{children}</span>;
  const Wrap = passive ? PassiveHint : TermHint;
  return hint ? <Wrap k={hint} className={className.includes("basis-full") ? "basis-full" : ""}>{chip}</Wrap> : chip;
}
