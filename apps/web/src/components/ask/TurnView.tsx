// One question and its result in the conversation: the question, then the progress line, an approval waiting for a
// person, a stopped turn, or the answer; the answer's sources below it on narrow screens. In the engineering view a
// quiet row adds the policy decision, "Re-ask as …" and the "View trace" button (the trace opens in a drawer).
import AnswerCard from "@/components/AnswerCard";
import CitationList from "@/components/CitationList";
import type { TimelineItem } from "@/components/EventTimeline";
import { ControlHint, TermHint } from "@/components/Hint";
import HitlCard from "@/components/HitlCard";
import Icon from "@/components/Icon";
import { PERSONAS } from "@/lib/api";
import { useEngineering } from "@/lib/engineering";
import { displayName } from "@/lib/present";
import AskProgress from "./AskProgress";

export type Turn = { id: string; thread: string; question: string; items: TimelineItem[]; user: string; groups: string[] };
type Persona = (typeof PERSONAS)[number]["user"];

type Props = {
  turn: Turn;
  running: boolean; // this turn is the one streaming now
  waitingApproval: boolean; // this turn's write action is waiting for a decision
  busy: boolean;
  compare: boolean;
  railShown: boolean; // wide screens list the sources in the right rail instead of under the answer
  activeSource: number | null;
  onSource: (n: number, scroll: boolean) => void;
  onDecide: (approved: boolean) => void;
  onTrace: (opener: HTMLButtonElement) => void;
  onReAsk: (user: Persona) => void;
};

export default function TurnView({ turn: t, running, waitingApproval, busy, compare, railShown, activeSource, onSource, onDecide, onTrace, onReAsk }: Props) {
  const engineering = useEngineering();
  const find = <T extends TimelineItem["event"]["type"]>(type: T) => t.items.find((it) => it.event.type === type)?.event as Extract<TimelineItem["event"], { type: T }> | undefined;
  const answer = find("answer");
  const policy = find("policy");
  const failed = find("error");
  const hitl = waitingApproval ? t.items.find((it) => it.event.type === "hitl" && it.hitlDecision === undefined)?.event : undefined;
  const cited = answer?.data.citations ?? [];

  return (
    <div className="space-y-3">
      {compare && (
        <div className="flex flex-wrap items-center gap-2 border-b border-rule pb-2 text-sm">
          <span className="font-semibold">As {displayName(t.user)}</span>
          {engineering && t.groups.map((g) => (
            <TermHint key={g} k="nav.group"><span className="rounded-full bg-surface-muted px-2 py-0.5 font-mono text-xs text-fg-muted ring-1 ring-rule">{g}</span></TermHint>
          ))}
        </div>
      )}

      <div className="flex items-start gap-3">
        <span aria-hidden className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-accent-soft text-xs font-semibold text-accent">{t.user.charAt(0).toUpperCase()}</span>
        <div className="min-w-0">
          <p className="text-xs text-fg-muted">{displayName(t.user)} asked</p>
          <p className="break-words text-lg font-medium leading-snug">{t.question}</p>
        </div>
      </div>

      <div className="space-y-3 sm:pl-11">
        {answer ? (
          <AnswerCard answer={answer.data} activeSource={activeSource} onSource={onSource} />
        ) : hitl?.type === "hitl" ? (
          <HitlCard tool={hitl.data.tool} arguments={hitl.data.arguments} reason={hitl.data.reason} busy={busy} onDecide={onDecide} />
        ) : failed ? (
          <div role="alert" className="rounded-card border border-bad/30 bg-bad-soft p-4 text-sm">
            <p className="flex items-center gap-2 font-semibold text-bad"><Icon name="alert" /> The question stopped before an answer</p>
            <p className="mt-1 break-words">{failed.data.message}</p>
            <p className="mt-1 text-fg-muted">Nothing unchecked was shown. Ask again in a moment.</p>
          </div>
        ) : running ? (
          <AskProgress events={t.items.map((it) => it.event)} />
        ) : null}

        {cited.length > 0 && (
          <div className={railShown ? "xl:hidden" : ""}>
            <p className="mb-2 text-xs font-semibold tracking-[0.12em] text-fg-muted">SOURCES</p>
            <CitationList citations={cited} active={activeSource} anchor={t.id} />
          </div>
        )}

        {engineering && t.items.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 text-xs text-fg-muted">
            {policy && (
              <TermHint k={policy.data.allow ? "chat.policyAllow" : "chat.policyDeny"}><span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-medium ${policy.data.allow ? "bg-good-soft text-good" : "bg-bad-soft text-bad"}`}>
                policy {policy.data.allow ? "allow" : "deny"}
              </span></TermHint>
            )}
            {answer && !busy && PERSONAS.filter((p) => p.user !== t.user).map((p) => (
              <ControlHint key={p.user} k="chat.reask"><button type="button" onClick={() => onReAsk(p.user)} className="rounded-full border border-rule px-2.5 py-0.5 hover:border-accent hover:text-accent">
                Re-ask as {p.user}
              </button></ControlHint>
            ))}
            <ControlHint k="chat.trace"><button type="button" onClick={(e) => onTrace(e.currentTarget)} className="ml-auto inline-flex items-center gap-1 rounded-full border border-rule px-2.5 py-0.5 hover:border-accent hover:text-accent">
              <Icon name="code" className="h-3.5 w-3.5" /> View trace
            </button></ControlHint>
          </div>
        )}
      </div>
    </div>
  );
}
