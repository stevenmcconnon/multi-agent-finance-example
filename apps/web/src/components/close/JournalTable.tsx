// A journal entry as debit and credit columns with totals, a balanced check and, folded, the balances it moves.
// Display only: totals come from lib/money.ts and the before/after balances from the server.
import { ControlHint, TermHint, TERM } from "@/components/Hint";
import Icon from "@/components/Icon";
import { lineTotals, usd } from "@/lib/money";
import type { Balance, JournalLine } from "@/lib/schemas";
import BalanceTable from "./BalanceTable";
import { FIGURE, NUM } from "./styles";

/** Debits and credits are totalled and checked in integer cents. Each figure opens its source. */
export default function JournalTable({ lines, balances = [], accounts = {}, onFigure }: { lines: JournalLine[]; balances?: Balance[]; accounts?: Record<string, string>; onFigure: (el: HTMLButtonElement) => void }) {
  const names = { ...accounts, ...Object.fromEntries(balances.map((b) => [b.account, b.name])) };
  const t = lineTotals(lines);
  const figure = (cents: number) =>
    cents ? (
      <ControlHint k="figure.open"><button onClick={(e) => onFigure(e.currentTarget)} className={FIGURE}>{usd(cents)}</button></ControlHint>
    ) : (
      <span aria-label="none" className="text-fg-muted/50">—</span>
    );
  return (
    <div className="space-y-2">
      <div className="overflow-hidden rounded-lg border border-rule">
        <table className="w-full table-fixed text-sm">
          <thead className="bg-surface-muted text-left text-[11px] font-semibold uppercase tracking-wider text-fg-muted">
            <tr>
              <th scope="col" className="px-3 py-1.5"><TermHint k="journal.account" className={TERM}>Account</TermHint></th>
              <th scope="col" className="w-[28%] px-3 py-1.5 text-right sm:w-36"><TermHint k="journal.debit" className={TERM}>Debit</TermHint></th>
              <th scope="col" className="w-[28%] px-3 py-1.5 text-right sm:w-36"><TermHint k="journal.credit" className={TERM}>Credit</TermHint></th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l, i) => (
              <tr key={i} className="border-t border-rule">
                <th scope="row" className={`break-words px-3 py-2 text-left font-normal ${l.credit_cents && !l.debit_cents ? "sm:pl-8" : ""}`}>
                  <span className="mr-1.5 text-xs tabular text-fg-muted">{l.account}</span>
                  {names[l.account]}
                </th>
                <td className={`px-3 py-2 ${NUM}`}>{figure(l.debit_cents)}</td>
                <td className={`px-3 py-2 ${NUM}`}>{figure(l.credit_cents)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t border-rule bg-surface-muted/60 font-semibold">
              <th scope="row" className="px-3 py-2 text-left">
                <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <TermHint k="journal.total" className={TERM}>Total</TermHint>
                  {t.balanced ? (
                    <TermHint k="journal.balanced" className="inline-flex items-center gap-1 text-xs font-medium text-good"><Icon name="check" className="h-3.5 w-3.5" />Balanced</TermHint>
                  ) : (
                    <span className="text-xs font-medium text-bad">Out of balance by {usd(Math.abs(t.debit - t.credit))}</span>
                  )}
                </span>
              </th>
              <td className={`px-3 py-2 ${NUM}`}>{usd(t.debit)}</td>
              <td className={`px-3 py-2 ${NUM}`}>{usd(t.credit)}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      {balances.length > 0 && (
        <details className="group text-sm">
          <summary className="inline-flex cursor-pointer list-none items-center gap-1 rounded text-xs font-medium text-fg-muted hover:text-fg">
            <Icon name="chevron" className="h-3.5 w-3.5 -rotate-90 transition-transform group-open:rotate-0" />
            Effect on balances
          </summary>
          <div className="mt-2">
            <BalanceTable
              caption="Balance before and after this entry"
              rows={balances.map((b) => ({ key: b.account, label: `${b.account} ${b.name}`, before: b.before_cents, after: b.after_cents }))}
              onAfter={(_, el) => onFigure(el)}
            />
          </div>
        </details>
      )}
    </div>
  );
}
