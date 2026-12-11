// The one calm progress line while a question runs: the current step in plain words, five segments, and a skeleton
// the size of an answer so the page does not jump when the answer lands.
import { PROGRESS_STEPS, progressStep } from "@/lib/present";
import type { TurnEvent } from "@/lib/schemas";

export default function AskProgress({ events }: { events: TurnEvent[] }) {
  const step = progressStep(events);
  return (
    <div role="status" aria-live="polite" className="rounded-card border border-rule bg-surface p-5 shadow-card">
      <div className="flex items-center gap-2.5 text-sm font-medium">
        <span aria-hidden className="h-4 w-4 animate-spin rounded-full border-2 border-accent/25 border-t-accent" />
        <span>{PROGRESS_STEPS[step]}…</span>
        <span className="ml-auto text-xs font-normal text-fg-muted tabular">
          Step {step + 1} of {PROGRESS_STEPS.length}
        </span>
      </div>
      <div aria-hidden className="mt-3 grid grid-cols-5 gap-1">
        {PROGRESS_STEPS.map((s, i) => (
          <span key={s} className={`h-1 rounded-full transition-colors ${i <= step ? "bg-accent" : "bg-rule"}`} />
        ))}
      </div>
      <div aria-hidden className="mt-5 space-y-2.5">
        <span className="block h-3 w-11/12 animate-pulse rounded bg-surface-muted" />
        <span className="block h-3 w-4/5 animate-pulse rounded bg-surface-muted" />
        <span className="block h-3 w-2/3 animate-pulse rounded bg-surface-muted" />
      </div>
    </div>
  );
}
