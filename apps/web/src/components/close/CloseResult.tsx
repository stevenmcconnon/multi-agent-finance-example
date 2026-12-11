// The outcome banner after a decision: what posted, what was refused, what carries forward and the balances after posting.
// Display only: the page supplies the report and handles opening sources.
import Chip from "@/components/Chip";
import { TermHint } from "@/components/Hint";
import { outcomeWords, refusalText, type Tone } from "@/lib/close";
import { accountLabel, accountSource, touchedAccounts, type Source } from "@/lib/closeSources";
import type { CloseReport } from "@/lib/schemas";
import BalanceTable from "./BalanceTable";

const BANNER: Record<Tone, string> = {
  green: "border-green-600 bg-green-50 dark:bg-green-950/40",
  amber: "border-amber-600 bg-amber-50 dark:bg-amber-950/40",
  red: "border-red-600 bg-red-50 dark:bg-red-950/40",
  blue: "border-blue-600 bg-blue-50 dark:bg-blue-950/40",
  neutral: "border-neutral-400 bg-white dark:bg-neutral-900",
};

export default function CloseResult({ report, banner, accounts, bannerRef, onShow }: { report: CloseReport; banner: { tone: Tone; title: string; next: string }; accounts: Record<string, string>; bannerRef: React.Ref<HTMLElement>; onShow: (s: Source, el: HTMLElement) => void }) {
  const touched = touchedAccounts(report.entries);
  return (
    <section ref={bannerRef} tabIndex={-1} aria-label="Result" className={`space-y-2 rounded border-l-4 p-4 focus:outline-none focus-visible:outline-2 focus-visible:outline-blue-600 ${BANNER[banner.tone]}`}>
      <h2 className="text-lg font-semibold">{banner.title}</h2>
      {report.entries.length > 0 && (
        <ul className="space-y-1 text-sm">
          {report.entries.map((e) => {
            const p = report.posted.find((x) => x.id === e.id);
            const w = p && !p.ok ? outcomeWords(p.error) : null;
            return (
              <li key={e.id} className="break-words">
                <Chip tone={p ? (p.ok ? "green" : "red") : "amber"} hint={p ? (p.ok ? "result.posted" : "result.refused") : "result.notPosted"}>{p ? (p.ok ? "Posted" : "Refused") : "Not posted"}</Chip> <span className="font-medium">{e.memo}</span>
                {w ? <> — {w.words} <span className="text-xs text-neutral-600 dark:text-neutral-400">({w.code})</span></> : !p && " — not approved, so it stays a draft."}
              </li>
            );
          })}
        </ul>
      )}
      {report.carried_forward.length > 0 && (
        <div className="text-sm">
          <p className="font-medium"><TermHint k="result.carried">Carried forward to a person</TermHint></p>
          <ul className="ml-4 list-disc">{report.carried_forward.map((c) => <li key={c} className="break-words">{c}</li>)}</ul>
        </div>
      )}
      <p className="text-sm"><span className="font-medium">What to do next:</span> {banner.next}</p>
      {touched.length > 0 && Object.keys(report.adjusted_trial_balance).length > 0 && (
        <>
          <BalanceTable
            caption="Balances before and after posting, for the accounts the entries touch"
            rows={touched.map((a) => ({ key: a, label: accountLabel(a, accounts), before: report.unadjusted_trial_balance[a] ?? 0, after: report.adjusted_trial_balance[a] ?? 0 }))}
            onAfter={(r, el) => onShow(accountSource(r.key, report.entries, r.before, r.after), el)}
          />
          <p className="text-sm"><TermHint k={report.trial_balance_sums_to_zero ? "trial.zero" : "trial.notZero"}>{report.trial_balance_sums_to_zero ? "✓ The trial balance sums to zero." : "✗ The trial balance does not sum to zero."}</TermHint></p>
        </>
      )}
      {report.reason && report.status !== "closed" && <p className="break-words text-xs text-neutral-600 dark:text-neutral-400">Ledger reason: {refusalText(report.reason)}</p>}
    </section>
  );
}
