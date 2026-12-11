import { changeText, drCr } from "@/lib/money";

export type BalanceRow = { key: string; label: string; before: number; after: number };

/** Account balances before and after, as a trial balance reads them (Dr/Cr magnitudes). Wide: a table. Narrow: each account is a
 * name line over a before / after / change line, so a figure never wraps mid-number. The after figure opens its source. */
export default function BalanceTable({ caption, rows, onAfter }: { caption: string; rows: BalanceRow[]; onAfter?: (row: BalanceRow, el: HTMLButtonElement) => void }) {
  const cell = (head: string) => `flex flex-col px-0 py-0.5 sm:table-cell sm:py-1 sm:text-right ${head}`;
  const tag = (t: string) => <span aria-hidden className="text-xs text-neutral-500 sm:hidden">{t}</span>;
  return (
    <table className="block w-full text-sm sm:table">
      <caption className="block w-full pb-1 text-left font-medium sm:table-caption">{caption}</caption>
      <thead className="sr-only sm:table-header-group sm:not-sr-only">
        <tr className="text-left text-xs uppercase text-neutral-600 dark:text-neutral-400">
          <th scope="col" className="py-1 font-medium">Account</th>
          <th scope="col" className="py-1 text-right font-medium">Before</th>
          <th scope="col" className="py-1 text-right font-medium">After</th>
          <th scope="col" className="py-1 text-right font-medium">Change</th>
        </tr>
      </thead>
      <tbody className="block sm:table-row-group">
        {rows.map((r) => (
          <tr key={r.key} className="grid grid-cols-3 gap-x-1 border-t border-neutral-200 py-1 sm:table-row dark:border-neutral-800">
            <th scope="row" className="col-span-3 break-words py-0.5 text-left font-normal sm:table-cell sm:py-1">{r.label}</th>
            <td className={cell("whitespace-nowrap font-mono text-xs tabular-nums sm:text-sm")}>{tag("Before")}{drCr(r.before)}</td>
            <td className={cell("whitespace-nowrap font-mono text-xs tabular-nums sm:text-sm")}>
              {tag("After")}
              {onAfter ? (
                <button onClick={(e) => onAfter(r, e.currentTarget)} className="self-start rounded underline decoration-dotted focus-visible:outline-2 focus-visible:outline-blue-600 sm:self-auto">
                  {drCr(r.after)}
                </button>
              ) : (
                drCr(r.after)
              )}
            </td>
            <td className={cell("whitespace-nowrap font-mono text-xs tabular-nums sm:text-sm")}>{tag("Change")}{changeText(r.before, r.after)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
