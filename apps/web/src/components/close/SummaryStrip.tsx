// The summary header of a close: period, status, preparer and jump links. Display only: it does not compute the counts.
import { FOCUS } from "./styles";
import type { SummaryCount, Tone } from "@/lib/close";
import type { HintKey } from "@/lib/hints";
import Chip from "@/components/Chip";
import { ControlHint, TermHint } from "@/components/Hint";
import type { BooksSource } from "@/lib/schemas";

const STATUS: Record<Tone, HintKey> = { red: "status.red", amber: "status.amber", green: "status.green", blue: "status.blue", neutral: "status.neutral" };

/** What the controller is being asked, at a glance: the period and entity, the status in words, who prepared it and four counts
 * that jump to their section. A count of zero is a quiet line (a section that is not drawn has nothing to jump to). */
export default function SummaryStrip({ heading, pill, preparedBy, synthetic, counts, onJump }: {
  heading: string;
  pill: { label: string; tone: Tone };
  preparedBy?: string;
  synthetic?: BooksSource;
  counts: SummaryCount[];
  onJump: (key: SummaryCount["key"]) => void;
}) {
  return (
    <section aria-label="Summary" className="space-y-2 rounded border border-neutral-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h2 className="text-lg font-semibold">{heading}</h2>
        <Chip tone={pill.tone} hint={STATUS[pill.tone]} className="text-sm">{pill.label}</Chip>
        {synthetic && <TermHint k="books.synthetic" extra={`${synthetic.note} ${synthetic.seed ? `Seed: ${synthetic.seed}.` : ""}`.trim()}><Chip tone="amber">Synthetic books</Chip></TermHint>}
        {preparedBy && <TermHint k="summary.preparedBy" className="text-sm text-neutral-600 dark:text-neutral-400">Prepared by {preparedBy}</TermHint>}
      </div>
      <ul className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
        {counts.map((c) => {
          const blocker = c.key === "blockers" && c.n > 0;
          return (
            <li key={c.key}>
              {c.key === "blockers" && c.n === 0 ? (
                <span className="text-neutral-500">✓ {c.text}</span>
              ) : (
                <ControlHint k="summary.jump"><button onClick={() => onJump(c.key)} className={`rounded underline decoration-dotted underline-offset-2 ${blocker ? "font-semibold text-red-800 dark:text-red-200" : ""} ${FOCUS}`}>
                  {c.text}
                </button></ControlHint>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
