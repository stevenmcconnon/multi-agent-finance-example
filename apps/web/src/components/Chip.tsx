import type { Tone } from "@/lib/close";
import type { HintKey } from "@/lib/hints";
import { PassiveHint, TermHint } from "./Hint";

const TONE: Record<Tone, string> = {
  red: "bg-red-100 text-red-900 dark:bg-red-900/50 dark:text-red-100",
  amber: "bg-amber-100 text-amber-900 dark:bg-amber-900/50 dark:text-amber-100",
  green: "bg-green-100 text-green-900 dark:bg-green-900/50 dark:text-green-100",
  blue: "bg-blue-100 text-blue-900 dark:bg-blue-900/50 dark:text-blue-100",
  neutral: "bg-neutral-200 text-neutral-800 dark:bg-neutral-800 dark:text-neutral-200",
};

/** A short status in colour AND words; `hint` explains it on hover or focus (`passive`: hover only, for a chip inside a button). */
export default function Chip({ tone, children, className = "", hint = null, passive }: { tone: Tone; children: React.ReactNode; className?: string; hint?: HintKey | null; passive?: boolean }) {
  const chip = <span className={`inline-block max-w-full break-words rounded px-1.5 py-0.5 text-xs font-medium ${TONE[tone]} ${className}`}>{children}</span>;
  const Wrap = passive ? PassiveHint : TermHint;
  return hint ? <Wrap k={hint} className={className.includes("basis-full") ? "basis-full" : ""}>{chip}</Wrap> : chip;
}
