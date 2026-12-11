// Account balances before and after, change emphasised, as a compact responsive table. Display only: the page supplies the rows
// and what a click opens.
import { PassiveHint, TermHint, TERM } from "@/components/Hint";
import type { HintKey } from "@/lib/hints";
import DrCr from "./DrCr";
import { FIGURE } from "./styles";

export type BalanceRow = { key: string; label: string; before: number; after: number };

/** Balances as a trial balance reads them (Dr/Cr magnitudes). Wide: a table. Narrow: each account is a name line over a
 * before / after / change line, so a figure never wraps mid-number. The after figure opens its source. */
export default function BalanceTable({ caption, rows, onAfter }: { caption: string; rows: BalanceRow[]; onAfter?: (row: BalanceRow, el: HTMLButtonElement) => void }) {
  const cell = (extra = "") => `flex flex-col whitespace-nowrap py-0.5 tabular sm:table-cell sm:px-3 sm:py-1.5 sm:text-right ${extra}`;
  const tag = (t: string, k: HintKey) => <span aria-hidden className="text-[11px] text-fg-muted sm:hidden"><PassiveHint k={k}>{t}</PassiveHint></span>;
  // the header row is screen-reader-only on narrow screens: its hint is a focus stop only where the row is drawn
  const head = (t: string, k: HintKey) => <><span className="sm:hidden">{t}</span><span className="hidden sm:inline"><TermHint k={k} className={TERM}>{t}</TermHint></span></>;
  return (
    <table className="block w-full text-sm sm:table">
      <caption className="block w-full pb-1.5 text-left text-xs font-medium text-fg-muted sm:table-caption">{caption}</caption>
      <thead className="sr-only sm:table-header-group sm:not-sr-only">
        <tr className="border-b border-rule text-left text-[11px] font-semibold uppercase tracking-wider text-fg-muted">
          <th scope="col" className="py-1.5 font-semibold">{head("Account", "col.account")}</th>
          <th scope="col" className="px-3 py-1.5 text-right font-semibold">{head("Before", "col.before")}</th>
          <th scope="col" className="px-3 py-1.5 text-right font-semibold">{head("After", "col.after")}</th>
          <th scope="col" className="bg-accent-soft/60 px-3 py-1.5 text-right font-semibold text-fg">{head("Change", "col.change")}</th>
        </tr>
      </thead>
      <tbody className="block sm:table-row-group">
        {rows.map((r) => (
          <tr key={r.key} className="grid grid-cols-3 gap-x-2 border-b border-rule py-1.5 last:border-b-0 sm:table-row sm:py-0">
            <th scope="row" className="col-span-3 break-words py-0.5 text-left font-normal sm:table-cell sm:py-1.5">{r.label}</th>
            <td className={cell("text-fg-muted")}>{tag("Before", "col.before")}<span><DrCr cents={r.before} /></span></td>
            <td className={cell()}>
              {tag("After", "col.after")}
              {onAfter ? (
                <button onClick={(e) => onAfter(r, e.currentTarget)} className={`self-start sm:self-auto ${FIGURE}`}><DrCr cents={r.after} /></button>
              ) : (
                <span><DrCr cents={r.after} /></span>
              )}
            </td>
            <td className={cell("font-semibold sm:bg-accent-soft/60")}>{tag("Change", "col.change")}<span>{r.after === r.before ? <span className="font-normal text-fg-muted">no change</span> : <DrCr cents={r.after - r.before} />}</span></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
