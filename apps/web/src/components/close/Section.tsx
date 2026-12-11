// A titled, focusable part of the close document with a count, an optional one-line lead and an empty-state line.
// Layout only: it does not decide what goes inside.
import { PassiveHint } from "@/components/Hint";
import Icon from "@/components/Icon";

export default function Section({ id, title, count, empty, lead, children }: { id?: string; title: string; count: number; empty: string; lead?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section id={id} tabIndex={-1} aria-label={title} className="min-w-0 scroll-mt-24 space-y-3 focus:outline-none">
      <div className="space-y-0.5">
        <h2 className="flex items-center gap-2 text-[15px] font-semibold tracking-tight">
          {title}
          <PassiveHint k="section.count" className="rounded-full bg-surface-muted px-2 py-px text-xs font-semibold tabular text-fg-muted ring-1 ring-rule">{count}</PassiveHint>
        </h2>
        {lead && <p className="text-sm text-fg-muted">{lead}</p>}
      </div>
      {count ? children : (
        <p className="flex items-center gap-2 text-sm text-fg-muted">
          <Icon name="check" className="h-4 w-4 text-good" />
          {empty}
        </p>
      )}
    </section>
  );
}
