// Entries posted in an earlier run of a year-end close, read-only. No approve/reject controls: they are history, not part of the decision.
import Chip from "@/components/Chip";
import { entrySource, type Source } from "@/lib/closeSources";
import { lineTotals, usd } from "@/lib/money";
import type { CloseEntry } from "@/lib/schemas";
import JournalTable from "./JournalTable";
import Section from "./Section";

export default function PostedEarlier({ entries, accounts, onShow }: { entries: CloseEntry[]; accounts: Record<string, string>; onShow: (s: Source, el: HTMLElement) => void }) {
  if (!entries.length) return null;
  return (
    <Section title="Already posted" count={entries.length} empty="">
      <ul className="space-y-2">
        {entries.map((e) => (
          <li key={e.id} className="min-w-0 rounded border border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
            <details>
              <summary className="flex cursor-pointer flex-wrap items-center gap-x-3 gap-y-1 p-3 text-sm focus-visible:outline-2 focus-visible:outline-blue-600">
                <span className="min-w-0 flex-1 basis-56 break-words font-medium">{e.memo}</span>
                <span className="font-mono tabular-nums">{usd(lineTotals(e.lines).debit)}</span>
                <Chip tone="green" hint="posted.earlier" passive>Posted earlier</Chip>
              </summary>
              <div className="space-y-2 border-t border-neutral-200 p-3 dark:border-neutral-800">
                {e.why && <p className="break-words text-sm">{e.why}</p>}
                <JournalTable lines={e.lines} balances={e.balances} accounts={accounts} onFigure={(el) => onShow(entrySource(e, []), el)} />
              </div>
            </details>
          </li>
        ))}
      </ul>
    </Section>
  );
}
