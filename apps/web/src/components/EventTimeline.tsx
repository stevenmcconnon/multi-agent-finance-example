// The full agent trace of one turn, engineering view only: one vertical timeline of phases (safety check, plan,
// authorize, retrieve, approve, draft and verify), each with its agents' steps and who decided them (code, model, person).
// Values read as a designed panel: decisions as chips, step messages as named fields, tool calls as one compact table.
import { useEffect, useState } from "react";
import { ControlHint, TermHint, TERM } from "@/components/Hint";
import type { HintKey } from "@/lib/hints";
import { getConfig } from "@/lib/api";
import { answerOutcome, filingTitle, messageFields, middle, sectionLabel } from "@/lib/present";
import type { TurnEvent } from "@/lib/schemas";
import { groupTimelineItems, type TimelinePhase } from "@/lib/timeline";
import HitlCard from "./HitlCard";

export type TimelineItem = { event: TurnEvent; hitlDecision?: boolean };

type Props = { items: TimelineItem[]; busy: boolean; onDecide: (approved: boolean) => void };
type Kind = "deterministic" | "model" | "human";

// a dot per kind of decider; the words beside it carry the meaning, so colour is never the only signal
const KIND_DOT: Record<Kind, string> = { deterministic: "bg-info", model: "bg-violet-500", human: "bg-warn" };
const KIND_WORD: Record<Kind, string> = { deterministic: "Code", model: "Model", human: "Person" };
const KIND_HINT: Record<Kind, HintKey> = { deterministic: "kind.deterministic", model: "kind.model", human: "kind.human" };
const AGENT_HINT: Record<string, HintKey> = { Guardrail: "agent.Guardrail", Planner: "agent.Planner", Guard: "agent.Guard", Researcher: "agent.Researcher", Approver: "agent.Approver", Writer: "agent.Writer", Judge: "agent.Judge" };

const PHASE: Record<TimelinePhase, { eyebrow: string; title: string; hint: HintKey; className: string }> = { // className: the phase dot
  guardrail: {
    eyebrow: "SAFETY CHECK",
    title: "Inspect and redact the turn boundary",
    hint: "phase.guardrail",
    className: "bg-accent",
  },
  interpret: {
    eyebrow: "INTERPRET",
    title: "Understand the question",
    hint: "phase.interpret",
    className: "bg-accent",
  },
  authorization: {
    eyebrow: "AUTHORIZE",
    title: "Apply policy to the verified identity",
    hint: "phase.authorization",
    className: "bg-accent",
  },
  planning: {
    eyebrow: "PLAN",
    title: "Choose allowed tools",
    hint: "phase.planning",
    className: "bg-accent",
  },
  retrieval: {
    eyebrow: "RETRIEVE + ACT",
    title: "Return authorized evidence",
    hint: "phase.retrieval",
    className: "bg-accent",
  },
  approval: {
    eyebrow: "HUMAN CHECK",
    title: "Approve or deny the action",
    hint: "phase.approval",
    className: "bg-warn",
  },
  verification: {
    eyebrow: "DRAFT + VERIFY",
    title: "Write from evidence, then check every claim",
    hint: "phase.verification",
    className: "bg-accent",
  },
  result: {
    eyebrow: "RESULT",
    title: "Grounded answer or safe abstention",
    hint: "phase.result",
    className: "bg-good",
  },
  error: {
    eyebrow: "ERROR",
    title: "The turn stopped safely",
    hint: "phase.error",
    className: "bg-bad",
  },
  system: {
    eyebrow: "SYSTEM",
    title: "Orchestration step",
    hint: "phase.system",
    className: "bg-accent",
  },
};

function InfoTip({ label, k }: { label: string; k: HintKey }) {
  return (
    <ControlHint k={k}>
      <button type="button" aria-label={`About: ${label}`} className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-rule text-xs font-semibold text-fg-muted hover:border-accent hover:text-accent">
        ?
      </button>
    </ControlHint>
  );
}

const Badge = ({ ok, children, hint }: { ok: boolean; children: React.ReactNode; hint: HintKey }) => (
  <TermHint k={hint}><span className={`rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${ok ? "bg-good-soft text-good ring-good/25" : "bg-bad-soft text-bad ring-bad/25"}`}>
    {children}
  </span></TermHint>
);
/** The head of a step: what it was, then who decided it, then any decision chips, on one wrapping line. */
const Head = ({ children }: { children: React.ReactNode }) => <div className="flex flex-wrap items-center gap-x-2 gap-y-1">{children}</div>;

const KindBadge = ({ kind }: { kind?: Kind }) =>
  kind ? <TermHint k={KIND_HINT[kind]}><span className="inline-flex items-center gap-1 rounded-full bg-surface-muted px-2 py-px text-xs font-medium text-fg-muted ring-1 ring-inset ring-rule"><span className={`h-1.5 w-1.5 rounded-full ${KIND_DOT[kind]}`} />{KIND_WORD[kind]}</span></TermHint> : null;

/** A small monospace token: a tool, an action, a list value. */
const Token = ({ children, title }: { children: React.ReactNode; title?: string }) => (
  <span title={title} className="inline-block max-w-full truncate rounded bg-surface-muted px-1.5 py-px align-middle font-mono text-xs text-fg ring-1 ring-inset ring-rule">{children}</span>
);

/** A step message ("intent=compare entities=['AAPL']") as a small definition grid, with any prose left over below. */
function Fields({ message }: { message: string }) {
  const { fields, rest } = messageFields(message);
  return (
    <>
      {fields.length > 0 && (
        <dl className="mt-1.5 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-xs">
          {fields.map(([key, values], i) => (
            <div key={`${key}-${i}`} className="contents">
              <dt className="pt-0.5 text-fg-muted">{key.replaceAll("_", " ")}</dt>
              <dd className="flex flex-wrap gap-1">{values.length ? values.map((v, j) => <Token key={j}>{v}</Token>) : <span className="text-fg-muted">none</span>}</dd>
            </div>
          ))}
        </dl>
      )}
      {rest && <p className="mt-1 text-fg-muted">{rest}</p>}
    </>
  );
}

/** One row per tool call: which tool, whether it worked (and came from cache), how long it took. */
function ToolTable({ items }: { items: TimelineItem[] }) {
  return (
    <Row label="Researcher">
      <Head>
        <span className="font-medium">{items.length === 1 ? "1 tool call" : `${items.length} tool calls`}</span>
        <KindBadge kind="deterministic" />
      </Head>
      <div className="mt-1.5 overflow-hidden rounded-lg border border-rule">
        <table className="w-full text-left text-sm">
          <caption className="sr-only">Tool calls</caption>
          <thead className="bg-surface-muted text-xs font-semibold text-fg-muted">
            <tr>
              <th scope="col" className="px-3 py-1.5">Tool</th>
              <th scope="col" className="px-3 py-1.5">Outcome</th>
              <th scope="col" className="px-3 py-1.5 text-right">Time</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-rule">
            {items.map(({ event: e }, i) =>
              e.type === "tool" ? (
                <tr key={i} className="align-top">
                  <td className="px-3 py-1.5 font-mono text-xs">{e.data.tool}{e.data.error && <span className="mt-0.5 block font-sans text-bad">{e.data.error}</span>}</td>
                  <td className="px-3 py-1.5">
                    <Badge ok={e.data.ok} hint={e.data.ok ? "trace.toolOk" : "trace.toolFailed"}>{e.data.ok ? "OK" : "Failed"}</Badge>
                    {e.data.from_cache && <span className="ml-1.5 text-xs text-fg-muted">cached</span>}
                  </td>
                  <td className="px-3 py-1.5 text-right font-mono text-xs tabular text-fg-muted">{e.data.latency_ms} ms</td>
                </tr>
              ) : null,
            )}
          </tbody>
        </table>
      </div>
    </Row>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <li className="gap-3 sm:flex">
      <span className="block shrink-0 pt-0.5 text-xs font-medium text-fg-muted sm:w-24"><TermHint k={AGENT_HINT[label] ?? null} className={TERM}>{label}</TermHint></span>
      <div className="min-w-0 flex-1 text-sm">{children}</div>
    </li>
  );
}

function EventRow({ item, index, busy, answered, onDecide }: { item: TimelineItem; index: number; busy: boolean; answered: boolean; onDecide: (approved: boolean) => void }) {
  // "uncited" only means something for a real answer: an abstention or an action has nothing to cite
  const { event: e, hitlDecision } = item;
  switch (e.type) {
    case "guardrail":
      return (
        <Row key={index} label="Guardrail">
          <Head>
            <strong className="font-medium">{e.data.stage === "input" ? "Input checked" : "Output checked"}</strong>
            <KindBadge kind="deterministic" />
            {e.data.injection_suspected && <Badge ok={false} hint="trace.injection">Injection suspected</Badge>}
            {e.data.uncited && answered && <Badge ok={false} hint="trace.uncited">Uncited output</Badge>}
            {!e.data.injection_suspected && e.data.redactions.length === 0 && !(e.data.uncited && answered) && <Badge ok hint="phase.guardrail">No issues found</Badge>}
          </Head>
          {e.data.redactions.length > 0 && <p className="mt-1 flex flex-wrap items-center gap-1 text-xs text-fg-muted">Redacted {e.data.redactions.map((r) => <Token key={r}>{r}</Token>)}</p>}
        </Row>
      );
    case "status":
      return (
        <Row key={index} label={e.data.agent ?? "Status"}>
          <Head>
            <Token>{e.data.node}</Token>
            <KindBadge kind={e.data.kind} />
          </Head>
          {e.data.message && <Fields message={e.data.message} />}
        </Row>
      );
    case "policy":
      return (
        <Row key={index} label="Guard">
          <Head>
            <Badge ok={e.data.allow} hint="trace.allow">{e.data.allow ? "Allowed" : "Denied"}</Badge>
            <KindBadge kind="deterministic" />
            {e.data.fail_closed && <TermHint k="trace.failClosed" className="text-xs font-semibold text-bad">Fail-closed (decided by outage)</TermHint>}
          </Head>
          <dl className="mt-1.5 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-xs">
            <dt className="pt-0.5 text-fg-muted">action</dt>
            <dd><Token>{e.data.action}</Token></dd>
            <dt className="pt-0.5 text-fg-muted">resource</dt>
            <dd className="min-w-0"><Token title={e.data.resource}>{middle(e.data.resource, 12)}</Token></dd>
            {e.data.policy_ids.length > 0 && (
              <>
                <dt className="pt-0.5 text-fg-muted">policies</dt>
                <dd className="flex flex-wrap gap-1">{e.data.policy_ids.map((id) => <Token key={id}>{id}</Token>)}</dd>
              </>
            )}
          </dl>
          {/* a reason that only repeats a policy id is already shown as its chip */}
          {e.data.reasons.some((r) => !e.data.policy_ids.includes(r)) && (
            <ul className="mt-1 ml-4 list-disc text-xs text-fg-muted">{e.data.reasons.filter((r) => !e.data.policy_ids.includes(r)).map((reason) => <li key={reason}>{reason}</li>)}</ul>
          )}
        </Row>
      );
    case "retrieval":
      return (
        <Row key={index} label="Researcher">
          <KindBadge kind="deterministic" />{" "}
          <TermHint k="trace.candidates" className={`ml-1 ${TERM}`}><span>
            {e.data.candidate_count} authorized candidates → <strong>{e.data.chunks.length ? `${e.data.chunks.length} kept after rerank` : "none relevant enough"}</strong>
          </span></TermHint>
          <ul className="mt-2 space-y-1 border-l-2 border-rule pl-3">
            {e.data.chunks.map((chunk, chunkIndex) => (
              <li key={`${chunk.document_id}-${chunkIndex}`} className="flex items-baseline gap-2 text-fg">
                <span className="min-w-0 flex-1 truncate">
                  {filingTitle(chunk.title ?? chunk.document_id).name}
                  {sectionLabel(chunk.section) && <span className="text-fg-muted"> · {chunk.section}</span>}
                </span>
                {chunk.score != null && <TermHint k="trace.score" className="font-mono text-xs text-fg-muted tabular">{chunk.score.toFixed(3)}</TermHint>}
              </li>
            ))}
          </ul>
        </Row>
      );
    case "tool":
      return <ToolTable items={[item]} />; // adjacent tool calls share one table: see EventTimeline
    case "token":
      return null;
    case "hitl":
      return (
        <Row key={index} label="Approver">
          <KindBadge kind="human" />
          <HitlCard tool={e.data.tool} arguments={e.data.arguments} reason={e.data.reason} decided={hitlDecision} busy={busy} onDecide={onDecide} />
        </Row>
      );
    case "answer":
      return null; // the page shows the answer above the trace
    case "error":
      return (
        <Row key={index} label="error">
          <p className="break-words rounded-lg bg-bad-soft p-2 text-bad">
            <span className="font-mono">{e.data.code}</span>: {e.data.message}
          </p>
        </Row>
      );
  }
}

/** Adjacent tool calls grouped into one run, so they render as one table; every other item stays on its own. */
function runs(items: TimelineItem[]): (TimelineItem | TimelineItem[])[] {
  const out: (TimelineItem | TimelineItem[])[] = [];
  for (const item of items) {
    const last = out.at(-1);
    if (item.event.type !== "tool") out.push(item);
    else if (Array.isArray(last)) last.push(item);
    else out.push([item]);
  }
  return out;
}

export default function EventTimeline({ items, busy, onDecide }: Props) {
  const tokens = items.filter((item) => item.event.type === "token").map((item) => (item.event.data as { text: string }).text).join("");
  const answer = items.find((item) => item.event.type === "answer")?.event;
  const hasAnswer = answer !== undefined;
  const answered = answer?.type === "answer" && answerOutcome(answer.data.reason, answer.data.abstained).kind === "answer";
  const [offline, setOffline] = useState(false);
  useEffect(() => {
    getConfig().then((c) => setOffline(c !== null && c.model_backend === "fake"));
  }, []);
  // The page shows the answer, and an approval that is still waiting, above this trace; the trace leaves them out.
  const lifted = (item: TimelineItem) => item.event.type === "answer" || (item.event.type === "hitl" && item.hitlDecision === undefined);
  const groups = groupTimelineItems(items.filter((item) => !lifted(item)));

  return (
    <div className="space-y-4">
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-fg-muted">
        <span>Who decided each step:</span>
        {(["deterministic", "model", "human"] as const).map((kind) => (
          <TermHint key={kind} k={KIND_HINT[kind]} extra={kind === "model" && offline ? "(Offline stand-in in this mode.)" : undefined}>
            <span className="inline-flex items-center gap-1"><span className={`h-2 w-2 rounded-full ${KIND_DOT[kind]}`} />{KIND_WORD[kind]}</span>
          </TermHint>
        ))}
      </p>

      <ol className="relative space-y-5 border-l-2 border-rule pl-5">
        {groups.map((group, groupIndex) => {
          const meta = PHASE[group.phase];
          return (
            <li key={`${group.phase}-${groupIndex}`} className="relative" aria-labelledby={`phase-${groupIndex}`}>
              <span aria-hidden className={`absolute -left-[1.66rem] top-1 h-2.5 w-2.5 rounded-full ring-4 ring-surface ${meta.className}`} />
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-[0.68rem] font-semibold tracking-[0.12em] text-fg-muted">{meta.eyebrow}</p>
                  <h3 id={`phase-${groupIndex}`} className="text-sm font-semibold">{meta.title}</h3>
                </div>
                <InfoTip label={meta.title} k={meta.hint} />
              </div>
              <ol className="mt-2 space-y-2.5">
                {runs(group.items).map((run, runIndex) =>
                  Array.isArray(run) ? <ToolTable key={runIndex} items={run} /> : <EventRow key={runIndex} item={run} index={runIndex} busy={busy} answered={answered} onDecide={onDecide} />,
                )}
              </ol>
            </li>
          );
        })}

        {tokens && !hasAnswer && (
          <li className="relative">
            <span aria-hidden className="absolute -left-[1.66rem] top-1 h-2.5 w-2.5 animate-pulse rounded-full bg-accent ring-4 ring-surface" />
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-[0.68rem] font-semibold tracking-[0.12em] text-fg-muted">LIVE DRAFT</p>
                <h3 className="text-sm font-semibold">Writer is composing from evidence</h3>
              </div>
              <InfoTip label="Live draft" k="phase.live" />
            </div>
            <p className="mt-2 whitespace-pre-wrap break-words text-sm text-fg-muted">{tokens}</p>
          </li>
        )}
      </ol>

      {busy && <p className="animate-pulse text-sm text-fg-muted">Supervisor is moving to the next checkpoint…</p>}
    </div>
  );
}
