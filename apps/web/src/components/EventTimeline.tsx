import { useEffect, useState } from "react";
import { ControlHint, TermHint, TERM } from "@/components/Hint";
import type { HintKey } from "@/lib/hints";
import { getConfig } from "@/lib/api";
import { answerOutcome, sectionLabel } from "@/lib/present";
import type { TurnEvent } from "@/lib/schemas";
import { groupTimelineItems, type TimelinePhase } from "@/lib/timeline";
import HitlCard from "./HitlCard";

export type TimelineItem = { event: TurnEvent; hitlDecision?: boolean };

type Props = { items: TimelineItem[]; busy: boolean; onDecide: (approved: boolean) => void };
type Kind = "deterministic" | "model" | "human";

const KIND_STYLE: Record<Kind, string> = {
  deterministic: "bg-teal-100 text-teal-800 dark:bg-teal-900/60 dark:text-teal-200",
  model: "bg-violet-100 text-violet-800 dark:bg-violet-900/60 dark:text-violet-200",
  human: "bg-amber-100 text-amber-800 dark:bg-amber-900/60 dark:text-amber-200",
};
const KIND_HINT: Record<Kind, HintKey> = { deterministic: "kind.deterministic", model: "kind.model", human: "kind.human" };
const AGENT_HINT: Record<string, HintKey> = { Guardrail: "agent.Guardrail", Planner: "agent.Planner", Guard: "agent.Guard", Researcher: "agent.Researcher", Approver: "agent.Approver", Writer: "agent.Writer", Judge: "agent.Judge" };

const PHASE: Record<TimelinePhase, { eyebrow: string; title: string; hint: HintKey; className: string }> = {
  guardrail: {
    eyebrow: "SAFETY CHECK",
    title: "Inspect and redact the turn boundary",
    hint: "phase.guardrail",
    className: "border-cyan-300 bg-cyan-50/70 dark:border-cyan-800 dark:bg-cyan-950/25",
  },
  interpret: {
    eyebrow: "INTERPRET",
    title: "Understand the question",
    hint: "phase.interpret",
    className: "border-violet-300 bg-violet-50/70 dark:border-violet-800 dark:bg-violet-950/25",
  },
  authorization: {
    eyebrow: "AUTHORIZE",
    title: "Apply policy to the verified identity",
    hint: "phase.authorization",
    className: "border-teal-300 bg-teal-50/70 dark:border-teal-800 dark:bg-teal-950/25",
  },
  planning: {
    eyebrow: "PLAN",
    title: "Choose allowed tools",
    hint: "phase.planning",
    className: "border-indigo-300 bg-indigo-50/70 dark:border-indigo-800 dark:bg-indigo-950/25",
  },
  retrieval: {
    eyebrow: "RETRIEVE + ACT",
    title: "Return authorized evidence",
    hint: "phase.retrieval",
    className: "border-sky-300 bg-sky-50/70 dark:border-sky-800 dark:bg-sky-950/25",
  },
  approval: {
    eyebrow: "HUMAN CHECK",
    title: "Approve or deny the action",
    hint: "phase.approval",
    className: "border-amber-300 bg-amber-50/70 dark:border-amber-800 dark:bg-amber-950/25",
  },
  verification: {
    eyebrow: "DRAFT + VERIFY",
    title: "Write from evidence, then check every claim",
    hint: "phase.verification",
    className: "border-fuchsia-300 bg-fuchsia-50/60 dark:border-fuchsia-800 dark:bg-fuchsia-950/20",
  },
  result: {
    eyebrow: "RESULT",
    title: "Grounded answer or safe abstention",
    hint: "phase.result",
    className: "border-emerald-300 bg-emerald-50/60 dark:border-emerald-800 dark:bg-emerald-950/20",
  },
  error: {
    eyebrow: "ERROR",
    title: "The turn stopped safely",
    hint: "phase.error",
    className: "border-red-300 bg-red-50/70 dark:border-red-800 dark:bg-red-950/25",
  },
  system: {
    eyebrow: "SYSTEM",
    title: "Orchestration step",
    hint: "phase.system",
    className: "border-neutral-300 bg-white dark:border-neutral-800 dark:bg-neutral-900",
  },
};

function InfoTip({ label, k }: { label: string; k: HintKey }) {
  return (
    <ControlHint k={k}>
      <button type="button" aria-label={`About: ${label}`} className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-current text-xs font-bold opacity-60 transition hover:opacity-100 focus:opacity-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
        ?
      </button>
    </ControlHint>
  );
}

const Badge = ({ ok, children, hint }: { ok: boolean; children: React.ReactNode; hint: HintKey }) => (
  <TermHint k={hint} className="ml-1"><span className={`ml-1 rounded px-1.5 py-0.5 text-xs font-medium ${ok ? "bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-200" : "bg-red-100 text-red-800 dark:bg-red-900/50 dark:text-red-200"}`}>
    {children}
  </span></TermHint>
);

const KindBadge = ({ kind }: { kind?: Kind }) =>
  kind ? <TermHint k={KIND_HINT[kind]} className="ml-2"><span className={`rounded px-1.5 py-0.5 text-xs font-medium ${KIND_STYLE[kind]}`}>{kind}</span></TermHint> : null;

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <li className="flex gap-3">
      <span className="w-24 shrink-0 pt-0.5 text-right font-mono text-xs uppercase text-neutral-500"><TermHint k={AGENT_HINT[label] ?? null} className={TERM}>{label}</TermHint></span>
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
          {e.data.redactions.length > 0 && <span className="ml-2 text-neutral-600 dark:text-neutral-300">redacted: {e.data.redactions.join(", ")}</span>}
          {e.data.uncited && answered && <Badge ok={false} hint="trace.uncited">uncited output</Badge>}
          {!e.data.injection_suspected && e.data.redactions.length === 0 && !(e.data.uncited && answered) && <span className="ml-2 text-neutral-500">no issues found</span>}
        </Row>
      );
    case "status":
      return (
        <Row key={index} label={e.data.agent ?? "status"}>
          <span className="font-mono">{e.data.node}</span>
          <KindBadge kind={e.data.kind} />
          {e.data.message && <span className="text-neutral-500"> — {e.data.message}</span>}
        </Row>
      );
    case "policy":
      return (
        <Row key={index} label="Guard">
          <KindBadge kind="deterministic" />{" "}
          <Badge ok={e.data.allow} hint="trace.allow">{e.data.allow ? "allow" : "deny"}</Badge>{" "}
          <span className="break-all font-mono">{e.data.action}</span> on <span className="break-all font-mono">{e.data.resource}</span>
          {e.data.fail_closed && <TermHint k="trace.failClosed" className="ml-2 font-semibold text-red-700 dark:text-red-300">fail-closed (decided by outage)</TermHint>}
          {e.data.reasons.length > 0 && <ul className="ml-4 list-disc text-neutral-600 dark:text-neutral-400">{e.data.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
          {e.data.policy_ids.length > 0 && <p className="text-xs text-neutral-500">policies: {e.data.policy_ids.join(", ")}</p>}
        </Row>
      );
    case "retrieval":
      return (
        <Row key={index} label="Researcher">
          <KindBadge kind="deterministic" />{" "}
          <TermHint k="trace.candidates" className={TERM}><span>
            {e.data.candidate_count} authorized candidates → <strong>{e.data.chunks.length ? `${e.data.chunks.length} kept after rerank` : "none relevant enough"}</strong>
          </span></TermHint>
          <ul className="mt-2 space-y-1 border-l-2 border-sky-300 pl-3 dark:border-sky-700">
            {e.data.chunks.map((chunk, chunkIndex) => (
              <li key={`${chunk.document_id}-${chunkIndex}`} className="flex flex-wrap gap-x-2 text-neutral-700 dark:text-neutral-300">
                <span className="break-words">{chunk.title ?? chunk.document_id}</span>
                {sectionLabel(chunk.section) && <span className="text-neutral-500">{chunk.section}</span>}
                {chunk.score != null && <TermHint k="trace.score" className="font-mono text-xs text-neutral-500">{chunk.score.toFixed(3)}</TermHint>}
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
          <span className="text-neutral-500"> · {e.data.latency_ms} ms{e.data.from_cache && " · cached"}</span>
          {e.data.error && <p className="text-red-700 dark:text-red-300">{e.data.error}</p>}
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
          <p className="break-words rounded border border-red-300 bg-red-50 p-2 text-red-800 dark:border-red-800 dark:bg-red-950 dark:text-red-200">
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
    getConfig().then((c) => setOffline(c !== null && c.model_backend !== "bedrock"));
  }, []);
  // The page shows the answer, and an approval that is still waiting, above this trace; the trace leaves them out.
  const lifted = (item: TimelineItem) => item.event.type === "answer" || (item.event.type === "hitl" && item.hitlDecision === undefined);
  const groups = groupTimelineItems(items.filter((item) => !lifted(item)));

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-neutral-200 bg-white px-4 py-3 text-xs shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
        <strong className="mr-1 text-sm">How to read this turn</strong>
        {(["deterministic", "model", "human"] as const).map((kind) => (
          <TermHint key={kind} k={KIND_HINT[kind]} extra={kind === "model" && offline ? "(Offline stand-in in this mode.)" : undefined}><span className={`rounded-full px-2 py-1 font-medium ${KIND_STYLE[kind]}`}>{kind}</span></TermHint>
        ))}
        <span className="text-neutral-500">Hover, focus or tap a badge, agent name, or ? for context.</span>
      </div>

      {groups.map((group, groupIndex) => {
        const meta = PHASE[group.phase];
        return (
          <section key={`${group.phase}-${groupIndex}`} className={`rounded-xl border p-4 shadow-sm transition hover:shadow-md ${meta.className}`} aria-labelledby={`phase-${groupIndex}`}>
            <header className="flex items-start justify-between gap-3">
              <div>
                <p className="text-[0.68rem] font-bold tracking-[0.18em] text-neutral-500">{meta.eyebrow}</p>
                <h3 id={`phase-${groupIndex}`} className="font-semibold">{meta.title}</h3>
              </div>
              <InfoTip label={meta.title} k={meta.hint} />
            </header>
            <ol className="mt-3 space-y-2 border-l-2 border-current/15 pl-2">
              {group.items.map((item, itemIndex) => <EventRow key={itemIndex} item={item} index={itemIndex} busy={busy} answered={answered} onDecide={onDecide} />)}
            </ol>
          </section>
        );
      })}

      {tokens && !hasAnswer && (
        <section className={`rounded-xl border p-4 shadow-sm ${PHASE.verification.className}`}>
          <header className="mb-3 flex items-start justify-between gap-3">
            <div>
              <p className="text-[0.68rem] font-bold tracking-[0.18em] text-neutral-500">LIVE DRAFT</p>
              <h3 className="font-semibold">Writer is composing from evidence</h3>
            </div>
            <InfoTip label="Live draft" k="phase.live" />
          </header>
          <p className="whitespace-pre-wrap break-words text-sm text-neutral-600 dark:text-neutral-400">{tokens}</p>
        </section>
      )}

      {busy && <p className="animate-pulse px-4 text-sm text-neutral-500">Supervisor is moving to the next checkpoint…</p>}
    </div>
  );
}
