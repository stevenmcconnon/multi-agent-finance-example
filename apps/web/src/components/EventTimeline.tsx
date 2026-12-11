// The full agent trace of one turn, engineering view only: one vertical timeline of phases (safety check, plan,
// authorize, retrieve, approve, draft and verify), each with its agents' steps and who decided them (code, model, person).
import { useEffect, useState } from "react";
import { ControlHint, TermHint, TERM } from "@/components/Hint";
import type { HintKey } from "@/lib/hints";
import { getConfig } from "@/lib/api";
import { answerOutcome, filingTitle, sectionLabel } from "@/lib/present";
import type { TurnEvent } from "@/lib/schemas";
import { groupTimelineItems, type TimelinePhase } from "@/lib/timeline";
import HitlCard from "./HitlCard";

export type TimelineItem = { event: TurnEvent; hitlDecision?: boolean };

type Props = { items: TimelineItem[]; busy: boolean; onDecide: (approved: boolean) => void };
type Kind = "deterministic" | "model" | "human";

// a dot per kind of decider; the words beside it carry the meaning, so colour is never the only signal
const KIND_DOT: Record<Kind, string> = { deterministic: "bg-info", model: "bg-violet-500", human: "bg-warn" };
const KIND_WORD: Record<Kind, string> = { deterministic: "code", model: "model", human: "person" };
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
  <TermHint k={hint} className="ml-1"><span className={`ml-1 rounded-full px-2 py-0.5 text-xs font-medium ${ok ? "bg-good-soft text-good" : "bg-bad-soft text-bad"}`}>
    {children}
  </span></TermHint>
);

const KindBadge = ({ kind }: { kind?: Kind }) =>
  kind ? <TermHint k={KIND_HINT[kind]} className="ml-2"><span className="inline-flex items-center gap-1 text-xs text-fg-muted"><span className={`h-1.5 w-1.5 rounded-full ${KIND_DOT[kind]}`} />{KIND_WORD[kind]}</span></TermHint> : null;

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
          <KindBadge kind="deterministic" />{" "}
          <strong>{e.data.stage === "input" ? "Input checked" : "Output checked"}</strong>
          {e.data.injection_suspected && <Badge ok={false} hint="trace.injection">injection suspected</Badge>}
          {e.data.redactions.length > 0 && <span className="ml-2 text-fg-muted">redacted: {e.data.redactions.join(", ")}</span>}
          {e.data.uncited && answered && <Badge ok={false} hint="trace.uncited">uncited output</Badge>}
          {!e.data.injection_suspected && e.data.redactions.length === 0 && !(e.data.uncited && answered) && <span className="ml-2 text-fg-muted">no issues found</span>}
        </Row>
      );
    case "status":
      return (
        <Row key={index} label={e.data.agent ?? "status"}>
          <span className="font-mono">{e.data.node}</span>
          <KindBadge kind={e.data.kind} />
          {e.data.message && <span className="text-fg-muted"> — {e.data.message}</span>}
        </Row>
      );
    case "policy":
      return (
        <Row key={index} label="Guard">
          <KindBadge kind="deterministic" />{" "}
          <Badge ok={e.data.allow} hint="trace.allow">{e.data.allow ? "allow" : "deny"}</Badge>{" "}
          <span className="break-all font-mono">{e.data.action}</span> on <span className="break-all font-mono">{e.data.resource}</span>
          {e.data.fail_closed && <TermHint k="trace.failClosed" className="ml-2 font-semibold text-bad">fail-closed (decided by outage)</TermHint>}
          {e.data.reasons.length > 0 && <ul className="ml-4 list-disc text-fg-muted">{e.data.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
          {e.data.policy_ids.length > 0 && <p className="text-xs text-fg-muted">policies: {e.data.policy_ids.join(", ")}</p>}
        </Row>
      );
    case "retrieval":
      return (
        <Row key={index} label="Researcher">
          <KindBadge kind="deterministic" />{" "}
          <TermHint k="trace.candidates" className={TERM}><span>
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
      return (
        <Row key={index} label="Researcher">
          <KindBadge kind="deterministic" />{" "}
          <Badge ok={e.data.ok} hint={e.data.ok ? "trace.toolOk" : "trace.toolFailed"}>{e.data.ok ? "ok" : "failed"}</Badge>{" "}
          <span className="break-all font-mono">{e.data.tool}</span>
          <span className="text-fg-muted"> · {e.data.latency_ms} ms{e.data.from_cache && " · cached"}</span>
          {e.data.error && <p className="text-bad">{e.data.error}</p>}
        </Row>
      );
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
              <ol className="mt-2 space-y-1.5">
                {group.items.map((item, itemIndex) => <EventRow key={itemIndex} item={item} index={itemIndex} busy={busy} answered={answered} onDecide={onDecide} />)}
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
