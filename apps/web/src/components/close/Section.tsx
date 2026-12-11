// A titled, focusable block of the close screen with a count and an empty-state line. Layout only: it does not decide what goes inside.
import { PassiveHint } from "@/components/Hint";
export default function Section({ id, title, count, empty, children }: { id?: string; title: string; count: number; empty: string; children: React.ReactNode }) {
  return (
    <section id={id} tabIndex={-1} aria-label={title} className="scroll-mt-4 space-y-2 focus:outline-none">
      <h2 className="text-sm font-bold uppercase tracking-wide text-neutral-700 dark:text-neutral-300">
        {title} (<PassiveHint k="section.count">{count}</PassiveHint>)
      </h2>
      {count ? children : <p className="text-sm text-neutral-600 dark:text-neutral-400">{empty}</p>}
    </section>
  );
}
