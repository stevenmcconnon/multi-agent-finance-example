// One turn's result: the answer text with numbered source chips and a plain-words trust line, a completed action, or a
// friendly "no answer" that says why and what to try. The sources themselves are listed by the page (CitationList).
import { Link } from "react-router-dom";
import { useEngineering } from "@/lib/engineering";
import { answerOutcome, modelName, nextStep, plainFigures, splitCitations, trustLine } from "@/lib/present";
import type { Answer } from "@/lib/schemas";
import { TermHint, TERM } from "./Hint";
import Icon from "./Icon";

type Props = { answer: Answer; activeSource?: number | null; onSource?: (n: number, scroll: boolean) => void };

const TRUST_STYLE = { good: "text-good", warn: "text-warn", bad: "text-bad" } as const;

export default function AnswerCard({ answer, activeSource = null, onSource }: Props) {
  const engineering = useEngineering();
  const outcome = answerOutcome(answer.reason, answer.abstained);
  const v = answer.verification;

  if (outcome.kind === "done") {
    return (
      <div className="rounded-card border border-good/30 bg-good-soft p-4">
        <p className="flex items-center gap-2 font-semibold text-good">
          <Icon name="check" />
          <TermHint k="answer.done">{outcome.badge}</TermHint>
        </p>
        {answer.text && <p className="mt-1 break-words text-sm">{answer.text}</p>}
      </div>
    );
  }
  if (outcome.kind === "none") {
    const plain = !!answer.text && !answer.reason?.startsWith("action_");
    return (
      <div className="rounded-card border border-warn/30 bg-warn-soft p-4">
        <p className="flex flex-wrap items-center gap-2 font-semibold text-warn">
          <Icon name="info" />
          {/* for a plain non-answer the server's sentence already says why; an action keeps the headline and its detail */}
          <TermHint k="answer.none">{plain ? answer.text : outcome.headline || outcome.badge}</TermHint>
        </p>
        {answer.text && !plain && <p className="mt-1 break-words text-sm">{answer.text}</p>}
        <p className="mt-2 text-sm text-fg-muted">
          <span className="font-medium text-fg">What to try: </span>
          {nextStep(answer.reason)}
          {answer.reason === "no_relevant_evidence" && (
            <>
              {" "}
              <Link to="/documents" className="font-medium text-accent hover:underline">See your documents</Link>
            </>
          )}
        </p>
      </div>
    );
  }

  const count = answer.citations.length;
  const trust = trustLine(count, answer.confidence, v?.grounded);
  return (
    <div className="rounded-card border border-rule bg-surface p-5 shadow-card">
      <p className="whitespace-pre-wrap text-[1.0625rem] leading-relaxed [overflow-wrap:anywhere]">
        {/* the product view drops the XBRL bracket and tool name; the engineering view shows the text as written */}
        {splitCitations(engineering ? answer.text : plainFigures(answer.text), count).map((part, i) =>
          typeof part === "string" ? (
            part
          ) : (
            <button
              key={i}
              type="button"
              aria-label={`Source ${part}`}
              aria-pressed={activeSource === part}
              onClick={() => onSource?.(part, true)}
              onFocus={() => onSource?.(part, false)}
              className={`mx-0.5 inline-flex h-5 min-w-5 -translate-y-0.5 items-center justify-center rounded px-1 align-middle text-xs font-semibold tabular transition-colors ${
                activeSource === part ? "bg-accent text-on-accent" : "bg-accent-soft text-accent hover:bg-accent hover:text-on-accent"
              }`}
            >
              {part}
            </button>
          ),
        )}
      </p>
      <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-rule pt-3 text-sm">
        <span className={`flex items-center gap-1.5 font-medium ${TRUST_STYLE[trust.tone]}`}>
          <Icon name={trust.tone === "good" ? "shield" : "alert"} />
          <TermHint k="answer.verification" className={TERM}>{trust.text}</TermHint>
        </span>
        {engineering && (
          <span className="font-mono text-xs text-fg-muted">
            <TermHint k="answer.confidence" className={TERM}>confidence {Math.round(answer.confidence * 100)}%</TermHint>
            {v && ` · ${v.unsupported_claims.length} unsupported`}
            {v?.verifier_model && ` · checked by ${modelName(v.verifier_model)}`}
          </span>
        )}
      </div>
      {v && v.unsupported_claims.length > 0 && (
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-sm text-bad">
          {v.unsupported_claims.map((c) => <li key={c}>{c}</li>)}
        </ul>
      )}
    </div>
  );
}
