// Account balances before and after, as a responsive table. Display only: the page supplies the rows and what a click opens.
import { PassiveHint, TermHint, TERM } from "@/components/Hint";
import type { HintKey } from "@/lib/hints";
import DrCr from "./DrCr";

export type BalanceRow = { key: string; label: string; before: number; after: number };

/** Account balances before and after, as a trial balance reads them (Dr/Cr magnitudes). Wide: a table. Narrow: each account is a
 * name line over a before / after / change line, so a figure never wraps mid-number. The after figure opens its source. */
export default function BalanceTable({ caption, rows, onAfter }: { caption: string; rows: BalanceRow[]; onAfter?: (row: BalanceRow, el: HTMLButtonElement) => void }) {
  const cell = (head: string) => `flex flex-col px-0 py-0.5 sm:table-cell sm:py-1 sm:text-right ${head}`;
  const tag = (t: string, k: HintKey) => <span aria-hidden className="text-xs text-neutral-500 sm:hidden"><PassiveHint k={k}>{t}</PassiveHint></span>;
  // the header row is screen-reader-only on narrow screens: its hint is a focus stop only where the row is drawn
  const head = (t: string, k: HintKey) => <><span className="sm:hidden">{t}</span><span className="hidden sm:inline"><TermHint k={k} className={TERM}>{t}</TermHint></span></>;
  return (
    <table className="block w-full text-sm sm:table">
      <caption className="block w-full pb-1 text-left font-medium sm:table-caption">{caption}</caption>
      <thead className="sr-only sm:table-header-group sm:not-sr-only">
        <tr className="text-left text-xs uppercase text-neutral-600 dark:text-neutral-400">
          <th scope="col" className="py-1 font-medium">{head("Account", "col.account")}</th>
          <th scope="col" className="py-1 text-right font-medium">{head("Before", "col.before")}</th>
          <th scope="col" className="py-1 text-right font-medium">{head("After", "col.after")}</th>
          <th scope="col" className="py-1 text-right font-medium">{head("Change", "col.change")}</th>
        </tr>
      </thead>
      <tbody className="block sm:table-row-group">
        {rows.map((r) => (
          <tr key={r.key} className="grid grid-cols-3 gap-x-1 border-t border-neutral-200 py-1 sm:table-row dark:border-neutral-800">
            <th scope="row" className="col-span-3 break-words py-0.5 text-left font-normal sm:table-cell sm:py-1">{r.label}</th>
            <td className={cell("whitespace-nowrap font-mono text-xs tabular-nums sm:text-sm")}>{tag("Before", "col.before")}<span><DrCr cents={r.before} /></span></td>
            <td className={cell("whitespace-nowrap font-mono text-xs tabular-nums sm:text-sm")}>
              {tag("After", "col.after")}
              {onAfter ? (
                <button onClick={(e) => onAfter(r, e.currentTarget)} className="self-start rounded underline decoration-dotted focus-visible:outline-2 focus-visible:outline-blue-600 sm:self-auto">
                  <DrCr cents={r.after} />
                </button>
              ) : (
                <span><DrCr cents={r.after} /></span>
              )}
            </td>
            <td className={cell("whitespace-nowrap font-mono text-xs tabular-nums sm:text-sm")}>{tag("Change", "col.change")}<span><DrCr cents={r.after - r.before} /></span></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
