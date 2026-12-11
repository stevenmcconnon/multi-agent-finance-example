// Entries posted in an earlier run of a year-end close, read-only and folded. No approve/reject controls: they are history,
// not part of the decision.
import Chip from "@/components/Chip";
import Icon from "@/components/Icon";
import { entrySource, type Source } from "@/lib/closeSources";
import { lineTotals, usd } from "@/lib/money";
import type { CloseEntry } from "@/lib/schemas";
import JournalTable from "./JournalTable";
import Section from "./Section";

export default function PostedEarlier({ entries, accounts, onShow }: { entries: CloseEntry[]; accounts: Record<string, string>; onShow: (s: Source, el: HTMLElement) => void }) {
  if (!entries.length) return null;
  return (
    <Section title="Already posted" count={entries.length} empty="" lead="Posted in an earlier run of this close. Shown for reference.">
      <ul className="divide-y divide-rule overflow-hidden rounded-card border border-rule bg-surface shadow-card">
        {entries.map((e) => (
          <li key={e.id} className="min-w-0">
            <details className="group">
              <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 text-sm hover:bg-surface-muted/60">
                <Icon name="chevron" className="h-4 w-4 -rotate-90 text-fg-muted transition-transform group-open:rotate-0" />
                <span className="min-w-0 flex-1 basis-48 break-words font-medium">{e.memo}</span>
                <span className="font-semibold tabular">{usd(lineTotals(e.lines).debit)}</span>
                <Chip tone="green" hint="posted.earlier" passive>Posted earlier</Chip>
              </summary>
              <div className="space-y-2 border-t border-rule px-4 py-3">
                {e.why && <p className="break-words text-sm text-fg-muted">{e.why}</p>}
                <JournalTable lines={e.lines} balances={e.balances} accounts={accounts} onFigure={(el) => onShow(entrySource(e, []), el)} />
              </div>
            </details>
          </li>
        ))}
      </ul>
    </Section>
  );
}
