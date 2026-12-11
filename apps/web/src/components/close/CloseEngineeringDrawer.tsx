// "How this was prepared": the engineering detail of one close in a right-side drawer (a native modal <dialog>: the browser
// traps focus, Escape closes; the page returns focus to the button). The agents in order with what each did, run details,
// each entry's id and posting outcome, the explanation checker and the anomaly scorer. Only what the API returned.
import { useEffect, useRef, useState } from "react";
import { ControlHint, TermHint, TERM } from "@/components/Hint";
import Icon from "@/components/Icon";
import { outcomeWords, periodLabel, releaseLine } from "@/lib/close";
import { agentSteps, type AgentStep } from "@/lib/closeAgents";
import { accountLabel } from "@/lib/closeSources";
import type { CloseOutcome } from "@/lib/schemas";
import { BUTTON, EYEBROW } from "./styles";

const KIND: Record<AgentStep["kind"], { label: string; cls: string; hint: "kind.deterministic" | "kind.model" | "kind.human" }> = {
  code: { label: "code", cls: "bg-surface-muted text-fg-muted ring-rule", hint: "kind.deterministic" },
  model: { label: "model", cls: "bg-violet-500/10 text-violet-700 ring-violet-500/25 dark:text-violet-300", hint: "kind.model" },
  person: { label: "person", cls: "bg-warn-soft text-warn ring-warn/25", hint: "kind.human" },
};

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className={EYEBROW}>{title}</h3>
      {children}
    </section>
  );
}
const Row = ({ label, children }: { label: React.ReactNode; children: React.ReactNode }) => (
  <div className="grid grid-cols-[8.5rem_1fr] gap-3 px-3 py-2">
    <dt className="text-fg-muted">{label}</dt>
    <dd className="min-w-0 font-mono text-xs leading-5 [overflow-wrap:anywhere]">{children}</dd>
  </div>
);

export default function CloseEngineeringDrawer({ outcome, onClose }: { outcome: CloseOutcome; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const [copied, setCopied] = useState("");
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
  const copy = (text: string) => navigator.clipboard.writeText(text).then(() => setCopied("Copied"), () => setCopied("Could not copy; select the id and copy it by hand"));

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
                    <TermHint k={KIND[s.kind].hint}><span className={`rounded-full px-1.5 py-px font-mono text-[10px] ring-1 ring-inset ${KIND[s.kind].cls}`}>{KIND[s.kind].label}</span></TermHint>
                  </p>
                  {s.did.map((d) => <p key={d} className="break-words text-fg-muted">{d}</p>)}
                </div>
              </li>
            ))}
          </ol>
        </Block>

        <Block title="Run">
          <dl className="divide-y divide-rule rounded-lg border border-rule">
            <Row label="Thread">{outcome.thread_id}</Row>
            {traceId && (
              <Row label={<TermHint k="runDetails.trace" className={TERM}>Trace id</TermHint>}>
                <span className="flex flex-wrap items-center gap-2">
                  {traceId}
                  <ControlHint k="runDetails.copy"><button onClick={() => void copy(traceId)} className={`${BUTTON.quiet} font-sans`}>Copy</button></ControlHint>
                  <span role="status" className="font-sans text-fg-muted">{copied}</span>
                </span>
              </Row>
            )}
            {release && <Row label={<TermHint k="runDetails.release" className={TERM}>Agent and release</TermHint>}>{release}</Row>}
            <Row label="Status">{outcome.status}</Row>
            {src.books_source && <Row label="Books">{[src.books_source.kind, src.books_source.seed && `seed ${src.books_source.seed}`, src.books_source.note].filter(Boolean).join(" · ")}</Row>}
            {report?.reason && <Row label="Ledger reason">{report.reason}</Row>}
            {report?.errors.map((e) => <Row key={e} label="Error">{e}</Row>)}
          </dl>
        </Block>

        {src.entries.length > 0 && (
          <Block title="Entries and tool calls">
            <ul className="divide-y divide-rule rounded-lg border border-rule">
              {src.entries.map((e) => {
                const p = report?.posted.find((x) => x.id === e.id);
                const outcomeText = !report ? "not posted yet: waiting for a decision" : !p ? "post_journal_entry not called (not approved)" : p.ok ? "post_journal_entry: ok" : `post_journal_entry: ${outcomeWords(p.error).code}`;
                return (
                  <li key={e.id} className="space-y-0.5 px-3 py-2">
                    <p className="font-medium">{e.memo}</p>
                    <p className="break-all font-mono text-xs text-fg-muted">{e.id} · from {e.source} · {e.status}</p>
                    <p className={`font-mono text-xs ${p && !p.ok ? "text-bad" : p?.ok ? "text-good" : "text-fg-muted"}`}>{outcomeText}</p>
                  </li>
                );
              })}
            </ul>
          </Block>
        )}

        {src.commentary.length > 0 && (
          <Block title="Explanation checks">
            <ul className="divide-y divide-rule rounded-lg border border-rule">
              {src.commentary.map((c) => (
                <li key={c.account} className="flex flex-wrap items-baseline justify-between gap-x-3 px-3 py-2">
                  <span>{accountLabel(c.account, src.accounts)}</span>
                  <span className="font-mono text-xs text-fg-muted">
                    {c.grounded ? "passed" : "withheld"} · {c.citations.length} sources{c.verifier_model ? ` · verifier ${c.verifier_model}` : ""}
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
                <Row label="Model">{look.scorer.name} {look.scorer.version}</Row>
                <Row label="Fitted on">{look.scorer.history_lines} lines of history</Row>
                <Row label="Training data">{look.scorer.history_source}</Row>
                <Row label="History hash">{look.scorer.history_hash}</Row>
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
