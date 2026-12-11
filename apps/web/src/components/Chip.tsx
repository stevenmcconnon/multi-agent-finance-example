import type { Tone } from "@/lib/close";

const TONE: Record<Tone, string> = {
  red: "bg-red-100 text-red-900 dark:bg-red-900/50 dark:text-red-100",
  amber: "bg-amber-100 text-amber-900 dark:bg-amber-900/50 dark:text-amber-100",
  green: "bg-green-100 text-green-900 dark:bg-green-900/50 dark:text-green-100",
  blue: "bg-blue-100 text-blue-900 dark:bg-blue-900/50 dark:text-blue-100",
  neutral: "bg-neutral-200 text-neutral-800 dark:bg-neutral-800 dark:text-neutral-200",
};

/** A short status in colour AND words. */
export default function Chip({ tone, children, className = "" }: { tone: Tone; children: React.ReactNode; className?: string }) {
  return <span className={`inline-block max-w-full break-words rounded px-1.5 py-0.5 text-xs font-medium ${TONE[tone]} ${className}`}>{children}</span>;
}
