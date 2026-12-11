// A journal entry as debit/credit columns with totals and balances. Display only: the totals come from lib/money.ts.
import { ControlHint, TermHint, TERM } from "@/components/Hint";
import { lineTotals, usd } from "@/lib/money";
import type { Balance, JournalLine } from "@/lib/schemas";
import BalanceTable from "./BalanceTable";

/** A journal entry as debit and credit columns, totalled and checked in integer cents, then each touched account's
 * balance before and after this entry (computed by the server). Each figure opens its source. */
export default function JournalTable({ lines, balances = [], accounts = {}, onFigure }: { lines: JournalLine[]; balances?: Balance[]; accounts?: Record<string, string>; onFigure: (el: HTMLButtonElement) => void }) {
  const names = { ...accounts, ...Object.fromEntries(balances.map((b) => [b.account, b.name])) };
  const t = lineTotals(lines);
  const figure = (cents: number) =>
    cents ? (
      <ControlHint k="figure.open"><button onClick={(e) => onFigure(e.currentTarget)} className="rounded font-mono underline decoration-dotted focus-visible:outline-2 focus-visible:outline-blue-600">
        {usd(cents)}
      </button></ControlHint>
    ) : (
      <span aria-label="none">·</span>
    );
  return (
    <div className="space-y-1">
      <table className="w-full table-fixed text-sm">
        <thead className="text-left text-xs uppercase text-neutral-600 dark:text-neutral-400">
          <tr>
            <th scope="col" className="w-1/2 py-1"><TermHint k="journal.account" className={TERM}>Account</TermHint></th>
            <th scope="col" className="py-1 text-right"><TermHint k="journal.debit" className={TERM}>Debit</TermHint></th>
            <th scope="col" className="py-1 text-right"><TermHint k="journal.credit" className={TERM}>Credit</TermHint></th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l, i) => (
            <tr key={i} className="border-t border-neutral-200 dark:border-neutral-800">
              <th scope="row" className="break-words py-1 text-left font-normal">
                <span className="font-mono">{l.account}</span> {names[l.account]}
              </th>
              <td className="py-1 text-right">{figure(l.debit_cents)}</td>
              <td className="py-1 text-right">{figure(l.credit_cents)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t-2 border-neutral-400 font-semibold dark:border-neutral-600">
            <th scope="row" className="py-1 text-left"><TermHint k="journal.total" className={TERM}>Total</TermHint></th>
            <td className="py-1 text-right font-mono">{usd(t.debit)}</td>
            <td className="py-1 text-right font-mono">{usd(t.credit)}</td>
          </tr>
        </tfoot>
      </table>
      {balances.length > 0 && (
        <BalanceTable
          caption="Balance before and after this entry"
          rows={balances.map((b) => ({ key: b.account, label: `${b.account} ${b.name}`, before: b.before_cents, after: b.after_cents }))}
          onAfter={(_, el) => onFigure(el)}
        />
      )}
      <p className={`text-sm font-medium ${t.balanced ? "text-green-700 dark:text-green-300" : "text-red-700 dark:text-red-300"}`}>
        {t.balanced ? <TermHint k="journal.balanced">✓ Balanced</TermHint> : `✗ Out of balance by ${usd(Math.abs(t.debit - t.credit))}`}
      </p>
    </div>
  );
}
