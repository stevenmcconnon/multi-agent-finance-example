// The year-end note and the all-entries balance table above the entry list. Display only.
import { accountLabel } from "@/lib/closeSources";
import type { ClosePackage } from "@/lib/schemas";
import BalanceTable from "./BalanceTable";

export default function EntriesOverview({ pkg }: { pkg: ClosePackage }) {
  const before = pkg.trial_balance.before;
  return (
    <>
      {pkg.review.year_end && (
        <p role="note" className="mb-2 break-words rounded border border-indigo-300 bg-indigo-50 p-3 text-sm text-indigo-900 dark:border-indigo-700 dark:bg-indigo-950/40 dark:text-indigo-100">
          Year-end closing entry {pkg.review.year_end.closing_entry}: {pkg.review.year_end.why}
        </p>
      )}
      {Object.keys(before).length > 0 && (
        <div className="mb-2">
          <BalanceTable
            caption={`Balances before and after all ${pkg.entries.length} entries`}
            rows={Object.keys(before).map((a) => ({ key: a, label: accountLabel(a, pkg.accounts), before: before[a], after: pkg.trial_balance.after[a] }))}
          />
        </div>
      )}
    </>
  );
}
