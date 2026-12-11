// The outcome after a decision: the status, what posted, what was refused and why, what carries forward and, folded, the
// balances after posting. Display only: the page supplies the report and handles opening sources. Ledger codes are in the
// engineering drawer, not here.
import Chip from "@/components/Chip";
import { TermHint } from "@/components/Hint";
import Icon from "@/components/Icon";
import { outcomeWords, refusalText, type Tone } from "@/lib/close";
import { accountLabel, accountSource, touchedAccounts, type Source } from "@/lib/closeSources";
import type { CloseReport } from "@/lib/schemas";
import BalanceTable from "./BalanceTable";
import { EYEBROW } from "./styles";

const BANNER: Record<Tone, string> = {
  green: "border-good/40 before:bg-good",
  amber: "border-warn/40 before:bg-warn",
  red: "border-bad/40 before:bg-bad",
  blue: "border-info/40 before:bg-info",
  neutral: "border-rule before:bg-rule",
};
const ICON_BG: Record<Tone, string> = { green: "bg-good-soft text-good", amber: "bg-warn-soft text-warn", red: "bg-bad-soft text-bad", blue: "bg-info-soft text-info", neutral: "bg-surface-muted text-fg-muted" };

type Props = {
  report: CloseReport;
  banner: { tone: Tone; title: string; next: string };
  accounts: Record<string, string>;
  /** The reasons this browser sent with its rejections, by entry id (the report does not carry them). */
  rejected?: Record<string, string>;
  bannerRef: React.Ref<HTMLElement>;
  onShow: (s: Source, el: HTMLElement) => void;
};

export default function CloseResult({ report, banner, accounts, rejected = {}, bannerRef, onShow }: Props) {
  const touched = touchedAccounts(report.entries);
  const reason = report.reason && report.status !== "closed" ? refusalText(report.reason) : "";
  const why = reason && !banner.title.includes(reason) ? reason : ""; // the title may already say it
  return (
    <section ref={bannerRef} tabIndex={-1} aria-label="Result" className={`relative space-y-4 overflow-hidden rounded-card border bg-surface p-5 shadow-card before:absolute before:inset-y-0 before:left-0 before:w-1 focus:outline-none focus-visible:outline-2 focus-visible:outline-accent ${BANNER[banner.tone]}`}>
      <div className="flex gap-3">
        <span aria-hidden className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full ${ICON_BG[banner.tone]}`}>
          <Icon name={banner.tone === "green" ? "check" : "alert"} className="h-5 w-5" />
        </span>
        <div className="min-w-0 space-y-1">
          <h2 className={`font-semibold leading-snug ${banner.title.length > 90 ? "text-base" : "text-lg"}`}>{banner.title}</h2>
          <p className="text-sm text-fg-muted">{banner.next}</p>
          {why && <p className="break-words text-sm text-fg-muted">Why it is still open: {why}</p>}
        </div>
      </div>
      {report.entries.length > 0 && (
        <div className="space-y-1.5">
          <p className={EYEBROW}>What happened to each entry</p>
          <ul className="divide-y divide-rule rounded-lg border border-rule text-sm">
            {report.entries.map((e) => {
              const p = report.posted.find((x) => x.id === e.id);
              const w = p && !p.ok ? outcomeWords(p.error) : null;
              const note = !p ? (rejected[e.id] ?? e.rejection_note) : undefined; // typed in this session, else what the server kept
              return (
                <li key={e.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-3 py-2">
                  <Chip tone={p ? (p.ok ? "green" : "red") : note ? "red" : "amber"} hint={p ? (p.ok ? "result.posted" : "result.refused") : note ? "result.rejected" : "result.notPosted"}>{p ? (p.ok ? "Posted" : "Refused") : note ? "Rejected" : "Not posted"}</Chip>
                  <span className="min-w-0 flex-1 basis-48 break-words font-medium">{e.memo}</span>
                  {(w || !p) && <span className="basis-full break-words text-fg-muted sm:pl-[4.5rem]">{w ? w.words : note ? <>Not posted; it stays a draft. Reason given: “{note}”</> : "Not approved, so it stays a draft."}</span>}
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {report.carried_forward.length > 0 && (
        <div className="space-y-1.5 text-sm">
          <p className={EYEBROW}><TermHint k="result.carried">Carried forward to a person</TermHint></p>
          <ul className="ml-5 list-disc space-y-0.5">{report.carried_forward.map((c) => <li key={c} className="break-words">{c}</li>)}</ul>
        </div>
      )}
      {touched.length > 0 && Object.keys(report.adjusted_trial_balance).length > 0 && (
        <details className="group text-sm">
          <summary className="inline-flex cursor-pointer list-none items-center gap-1.5 rounded font-medium text-fg-muted hover:text-fg">
            <Icon name="chevron" className="h-4 w-4 -rotate-90 transition-transform group-open:rotate-0" />
            Balances after posting
            <TermHint k={report.trial_balance_sums_to_zero ? "trial.zero" : "trial.notZero"} className={`ml-2 text-xs font-medium ${report.trial_balance_sums_to_zero ? "text-good" : "text-bad"}`}>
              {report.trial_balance_sums_to_zero ? "Trial balance sums to zero" : "Trial balance does not sum to zero"}
            </TermHint>
          </summary>
          <div className="mt-3">
            <BalanceTable
              caption="Balances before and after posting, for the accounts the entries touch"
              rows={touched.map((a) => ({ key: a, label: accountLabel(a, accounts), before: report.unadjusted_trial_balance[a] ?? 0, after: report.adjusted_trial_balance[a] ?? 0 }))}
              onAfter={(r, el) => onShow(accountSource(r.key, report.entries, r.before, r.after), el)}
            />
          </div>
        </details>
      )}
    </section>
  );
}
