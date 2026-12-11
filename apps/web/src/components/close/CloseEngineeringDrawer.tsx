// "How this was prepared": the engineering detail of one close in a right-side drawer (a native modal <dialog>: the browser
// traps focus, Escape closes; the page returns focus to the button). The agents in order with what each did, run details,
// each entry's id and posting outcome, the explanation checker and the anomaly scorer. Only what the API returned.
// Values are shown as words in chips with the raw code beside them, and long ids are cut in the middle with Copy.
import { useEffect, useRef } from "react";
import Chip from "@/components/Chip";
import { TermHint, TERM } from "@/components/Hint";
import Icon from "@/components/Icon";
import { CodeValue, IdValue } from "@/components/TechValue";
import { outcomeWords, periodLabel, refusalText, releaseLine, statusPill, type Tone } from "@/lib/close";
import { agentSteps, type AgentStep } from "@/lib/closeAgents";
import { accountLabel } from "@/lib/closeSources";
import { humanize, modelName } from "@/lib/present";
import type { CloseOutcome } from "@/lib/schemas";
import { EYEBROW } from "./styles";

const KIND: Record<AgentStep["kind"], { label: string; cls: string; hint: "kind.deterministic" | "kind.model" | "kind.human" }> = {
  code: { label: "Code", cls: "bg-surface-muted text-fg-muted ring-rule", hint: "kind.deterministic" },
  model: { label: "Model", cls: "bg-violet-500/10 text-violet-700 ring-violet-500/25 dark:text-violet-300", hint: "kind.model" },
  person: { label: "Person", cls: "bg-warn-soft text-warn ring-warn/25", hint: "kind.human" },
};
const TOOL = "post_journal_entry"; // the ledger tool each approved entry is posted with (close/tools.py)

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className={EYEBROW}>{title}</h3>
      {children}
    </section>
  );
}
const Row = ({ label, children }: { label: React.ReactNode; children: React.ReactNode }) => (
  <div className="grid grid-cols-[8.5rem_minmax(0,1fr)] items-baseline gap-3 px-3 py-2">
    <dt className="text-fg-muted">{label}</dt>
    <dd className="min-w-0 leading-5 [overflow-wrap:anywhere]">{children}</dd>
  </div>
);
/** A ledger code in words, with the code itself in small monospace. */
const Reason = ({ code }: { code: string }) => (
  <span className="block space-y-0.5">
    <span className="block">{refusalText(code)}</span>
    {refusalText(code) !== code && <span className="block font-mono text-xs text-fg-muted">{code}</span>}
  </span>
);

export default function CloseEngineeringDrawer({ outcome, onClose }: { outcome: CloseOutcome; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
    closeButton.current?.focus();
  }, []);
  const pkg = outcome.package;
  const report = outcome.report;
  const src = (pkg ?? report)!;
  const steps = agentSteps(pkg, report);
  const traceId = outcome.trace_id ?? report?.trace_id;
  const release = releaseLine(src.agent_version, src.release);
  const look = pkg?.review.worth_a_look;
  const pill = statusPill(outcome.status, 0);

  return (
    <dialog
      ref={dialog}
      aria-labelledby="how-title"
      onClose={onClose}
      onClick={(e) => e.target === dialog.current && dialog.current.close()} // a click on the backdrop
      className="fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full max-w-none bg-surface p-0 text-fg shadow-pop backdrop:bg-ink/40 open:flex open:flex-col sm:w-[36rem]"
    >
      <header className="flex items-start gap-3 border-b border-rule px-5 py-4">
        <div className="min-w-0 flex-1">
          <p className={EYEBROW}>Engineering view</p>
          <h2 id="how-title" className="mt-1 font-semibold leading-snug">How this was prepared</h2>
          <p className="text-sm text-fg-muted">{periodLabel(src.period)} · {src.entity}</p>
        </div>
        <button ref={closeButton} type="button" onClick={() => dialog.current?.close()} aria-label="Close" className="rounded-lg p-1.5 text-fg-muted hover:bg-surface-muted hover:text-fg">
          <Icon name="plus" className="h-5 w-5 rotate-45" />
        </button>
      </header>

      <div className="flex-1 space-y-6 overflow-y-auto px-5 py-5 text-sm">
        <Block title="The agents, in order">
          <ol className="relative space-y-4 before:absolute before:top-2 before:bottom-2 before:left-[11px] before:w-px before:bg-rule">
            {steps.map((s, i) => (
              <li key={s.agent} className="relative flex gap-3">
                <span aria-hidden className="relative z-[1] flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-surface text-xs font-semibold tabular ring-1 ring-rule">{i + 1}</span>
                <div className="min-w-0 space-y-1">
                  <p className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold">{s.agent}</span>
                    <TermHint k={KIND[s.kind].hint}><span className={`rounded-full px-2 py-px text-xs font-medium ring-1 ring-inset ${KIND[s.kind].cls}`}>{KIND[s.kind].label}</span></TermHint>
                  </p>
                  {s.did.map((d) => <p key={d} className="break-words text-fg-muted">{d}</p>)}
                </div>
              </li>
            ))}
          </ol>
        </Block>

        <Block title="Run">
          <dl className="divide-y divide-rule rounded-lg border border-rule">
            <Row label="Status"><CodeValue words={pill.label} raw={outcome.status} tone={pill.tone} /></Row>
            <Row label="Thread"><IdValue id={outcome.thread_id} /></Row>
            {traceId && <Row label={<TermHint k="runDetails.trace" className={TERM}>Trace id</TermHint>}><IdValue id={traceId} /></Row>}
            {release && <Row label={<TermHint k="runDetails.release" className={TERM}>Agent and release</TermHint>}><span className="font-mono text-xs">{release}</span></Row>}
            {src.books_source && (
              <Row label="Books">
                <span className="flex flex-wrap items-center gap-1.5">
                  <Chip tone="neutral">{humanize(src.books_source.kind)}</Chip>
                  {src.books_source.seed != null && <span className="font-mono text-xs text-fg-muted">seed {src.books_source.seed}</span>}
                  {src.books_source.note && <span className="basis-full text-fg-muted">{src.books_source.note}</span>}
                </span>
              </Row>
            )}
            {report?.reason && <Row label="Ledger reason"><Reason code={report.reason} /></Row>}
            {report?.errors.map((e) => <Row key={e} label="Error"><Reason code={e} /></Row>)}
          </dl>
        </Block>

        {src.entries.length > 0 && (
          <Block title="Entries and tool calls">
            <div className="overflow-hidden rounded-lg border border-rule">
              <table className="w-full text-left">
                <thead className="bg-surface-muted text-xs font-semibold text-fg-muted">
                  <tr>
                    <th scope="col" className="px-3 py-1.5">Entry</th>
                    <th scope="col" className="px-3 py-1.5">Tool</th>
                    <th scope="col" className="px-3 py-1.5">Outcome</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-rule">
                  {src.entries.map((e) => {
                    const p = report?.posted.find((x) => x.id === e.id);
                    const [words, tone]: [string, Tone] = !report ? ["Waiting", "blue"] : !p ? ["Not called", "neutral"] : p.ok ? ["Posted", "green"] : ["Refused", "red"];
                    return (
                      <tr key={e.id} className="align-top">
                        <td className="min-w-0 px-3 py-2">
                          <p className="font-medium leading-snug">{e.memo}</p>
                          <p className="mt-0.5 flex flex-wrap gap-x-2 font-mono text-xs text-fg-muted"><span title={e.id}>{e.id}</span><span>{humanize(e.status)}</span></p>
                        </td>
                        <td className="px-3 py-2 font-mono text-xs">{report && p ? TOOL : <span className="text-fg-muted">—</span>}</td>
                        <td className="px-3 py-2">
                          <Chip tone={tone}>{words}</Chip>
                          {p && !p.ok && <span className="mt-0.5 block font-mono text-xs text-bad">{outcomeWords(p.error).code}</span>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Block>
        )}

        {src.commentary.length > 0 && (
          <Block title="Explanation checks">
            <ul className="divide-y divide-rule rounded-lg border border-rule">
              {src.commentary.map((c) => (
                <li key={c.account} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 px-3 py-2">
                  <span>{accountLabel(c.account, src.accounts)}</span>
                  <span className="flex flex-wrap items-center gap-2 text-xs text-fg-muted">
                    <Chip tone={c.grounded ? "green" : "red"}>{c.grounded ? "Passed" : "Withheld"}</Chip>
                    <span>{c.citations.length} sources</span>
                    {c.verifier_model && <span>checked by {modelName(c.verifier_model)}</span>}
                  </span>
                </li>
              ))}
            </ul>
          </Block>
        )}

        {look && (
          <Block title="Anomaly scorer">
            {look.scorer ? (
              <dl className="divide-y divide-rule rounded-lg border border-rule">
                <Row label="Model"><span className="font-mono text-xs">{look.scorer.name} {look.scorer.version}</span></Row>
                <Row label="Fitted on"><span className="tabular">{look.scorer.history_lines.toLocaleString("en-US")}</span> lines of history</Row>
                <Row label="Training data"><span className="font-mono text-xs">{look.scorer.history_source}</span></Row>
                <Row label="History hash"><IdValue id={look.scorer.history_hash} /></Row>
              </dl>
            ) : (
              <p className="text-fg-muted">{look.note || "No scorer ran for this close."}</p>
            )}
          </Block>
        )}
      </div>
    </dialog>
  );
}
