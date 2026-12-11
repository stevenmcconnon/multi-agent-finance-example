// The year-end note and, folded, the balances before and after all the entries. Display only.
import Icon from "@/components/Icon";
import { accountLabel } from "@/lib/closeSources";
import type { ClosePackage } from "@/lib/schemas";
import BalanceTable from "./BalanceTable";

export function YearEndNote({ pkg }: { pkg: ClosePackage }) {
  if (!pkg.review.year_end) return null;
  return (
    <p role="note" className="flex gap-3 break-words rounded-card border border-info/30 bg-info-soft p-4 text-sm">
      <Icon name="calendar" className="mt-0.5 h-4 w-4 text-info" />
      <span><span className="font-semibold">Fiscal year-end. </span>Closing entry {pkg.review.year_end.closing_entry}: {pkg.review.year_end.why}</span>
    </p>
  );
}

export default function EntriesOverview({ pkg }: { pkg: ClosePackage }) {
  const before = pkg.trial_balance.before;
  const keys = Object.keys(before);
  if (!keys.length) return null;
  const moved = keys.filter((a) => before[a] !== pkg.trial_balance.after[a]).length;
  return (
    <details className="group rounded-card border border-rule bg-surface shadow-card">
      <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-3 gap-y-1 rounded-card px-4 py-3 text-sm hover:bg-surface-muted/60">
        <Icon name="chevron" className="h-4 w-4 -rotate-90 text-fg-muted transition-transform group-open:rotate-0" />
        <span className="font-semibold">Effect on balances</span>
        <span className="text-fg-muted">{moved} of {keys.length} accounts move if every entry is approved</span>
      </summary>
      <div className="border-t border-rule px-4 py-3">
        <BalanceTable
          caption={`Balances before and after all ${pkg.entries.length} entries`}
          rows={keys.map((a) => ({ key: a, label: accountLabel(a, pkg.accounts), before: before[a], after: pkg.trial_balance.after[a] }))}
        />
      </div>
    </details>
  );
}
