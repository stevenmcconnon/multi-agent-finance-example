// A titled, focusable part of the close document with a count, an optional one-line lead and an empty-state line.
// `folded` makes it a native <details>, closed until opened, with that text (a total) beside the count in its summary.
// Layout only: it does not decide what goes inside.
import { PassiveHint } from "@/components/Hint";
import Icon from "@/components/Icon";

type Props = { id?: string; title: string; count: number; empty: string; lead?: React.ReactNode; folded?: string; children: React.ReactNode };

export default function Section({ id, title, count, empty, lead, folded, children }: Props) {
  const badge = <PassiveHint k="section.count" className="rounded-full bg-surface-muted px-2 py-px text-xs font-semibold tabular text-fg-muted ring-1 ring-rule">{count}</PassiveHint>;
  const leadLine = lead && <p className="text-sm text-fg-muted">{lead}</p>;
  if (folded && count)
    return (
      <section id={id} tabIndex={-1} aria-label={title} className="min-w-0 scroll-mt-24 focus:outline-none">
        <details className="group rounded-card border border-rule bg-surface/60">
          <summary className="flex cursor-pointer list-none items-center gap-2 rounded-card px-4 py-3 hover:bg-surface [&::-webkit-details-marker]:hidden">
            <Icon name="chevron" className="h-4 w-4 shrink-0 -rotate-90 text-fg-muted transition-transform group-open:rotate-0" />
            <h2 className="text-[15px] font-semibold tracking-tight">{title}</h2>
            {badge}
            <span className="ml-auto text-sm font-medium tabular text-fg-muted">{folded}</span>
          </summary>
          <div className="space-y-3 px-4 pb-4">
            {leadLine}
            {children}
          </div>
        </details>
      </section>
    );
  return (
    <section id={id} tabIndex={-1} aria-label={title} className="min-w-0 scroll-mt-24 space-y-3 focus:outline-none">
      <div className="space-y-0.5">
        <h2 className="flex items-center gap-2 text-[15px] font-semibold tracking-tight">
          {title}
          {badge}
        </h2>
        {leadLine}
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
