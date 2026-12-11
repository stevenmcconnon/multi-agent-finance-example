// One proposed journal entry: a row that opens to its journal, why, memory of earlier closes and approve/reject controls.
// It holds no decision state: marks, notes, selection and focus belong to the page, which passes them in.
import Chip from "@/components/Chip";
import { ControlHint, PassiveHint } from "@/components/Hint";
import type { HintKey } from "@/lib/hints";
import { earlierNotes, entryHeading, isYearEndEntry, type Tone } from "@/lib/close";
import { entrySource, type Source } from "@/lib/closeSources";
import { usd, lineTotals } from "@/lib/money";
import type { CloseEntry, CloseFinding } from "@/lib/schemas";
import JournalTable from "./JournalTable";
import Remembered from "./Remembered";
import { FIELD, FOCUS } from "./styles";

const STATE: Record<Tone, HintKey> = { neutral: "state.neutral", blue: "state.blue", green: "state.green", red: "state.red", amber: "state.amber" };

type Props = {
  entry: CloseEntry;
  open: boolean;
  /** True while a decision is pending: the row is a button and the approve/reject controls show. */
  deciding: boolean;
  active: boolean;
  state: { label: string; tone: Tone };
  findings: CloseFinding[];
  accounts: Record<string, string>;
  mark?: "approve" | "reject";
  note: string;
  noteSaved: boolean;
  canAct: boolean;
  /** Why the approve and reject buttons are disabled, when they are. */
  lock: HintKey | null;
  noteRef: React.Ref<HTMLTextAreaElement>;
  onSelect: () => void;
  onShow: (s: Source, el: HTMLElement) => void;
  onMark: (m: "approve" | "reject") => void;
  onNote: (text: string) => void;
  onCancelReject: () => void;
  onSaveNote: () => void;
};

export default function CloseEntryCard({ entry: e, open, deciding, active, state, findings, accounts, mark, note, noteSaved, canAct, lock, noteRef, onSelect, onShow, onMark, onNote, onCancelReject, onSaveNote }: Props) {
  const total = lineTotals(e.lines);
  const memory = earlierNotes(e);
  const showSource = (el: HTMLElement) => onShow(entrySource(e, findings), el);
  return (
    <li className={`min-w-0 scroll-mt-4 rounded border bg-white dark:bg-neutral-900 ${deciding && active ? "border-blue-500" : "border-neutral-200 dark:border-neutral-800"}`}>
      <ControlHint k={deciding ? "entry.row" : "entry.rowDone"} disabled={!deciding} className="w-full">
      <button id={`entry-${e.id}`} aria-expanded={open} disabled={!deciding} onClick={onSelect} className={`flex w-full items-start gap-2 p-3 text-left text-sm disabled:cursor-default ${FOCUS}`}>
        <span aria-hidden className={`mt-0.5 shrink-0 text-neutral-600 transition-transform dark:text-neutral-400 ${open ? "rotate-90" : ""}`}>▸</span>
        <span className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1">
          {isYearEndEntry(e) && <Chip tone="blue" hint="entry.yearEnd" passive className="basis-full">{entryHeading(e)}</Chip>}
          <span className="min-w-0 flex-1 basis-56 break-words font-medium">{e.memo}</span>
          <PassiveHint k="entry.amount" className="font-mono tabular-nums">{usd(total.debit)}</PassiveHint>
          <Chip tone={state.tone} hint={STATE[state.tone]} passive>{state.label}</Chip>
          {memory.chip && <Chip tone="neutral" hint="entry.memory" passive>{memory.chip}</Chip>}
          {deciding && <span className="text-xs font-medium text-blue-800 underline dark:text-blue-300">{open ? "Hide" : "Review"}</span>}
        </span>
      </button>
      </ControlHint>
      {open && (
        <div className="space-y-2 border-t border-neutral-200 p-3 dark:border-neutral-800">
          <p className="break-words text-sm">{e.why}</p>
          {memory.notes.map((n) => (
            <Remembered key={`${n.period}-${n.quote}`} {...n} />
          ))}
          <ControlHint k="entry.source"><button onClick={(ev) => showSource(ev.currentTarget)} className={`rounded text-xs underline ${FOCUS}`}>
            Source record{e.finding ? ` (${e.finding.kind.replaceAll("_", " ")})` : ""}
          </button></ControlHint>
          <JournalTable lines={e.lines} balances={e.balances} accounts={accounts} onFigure={showSource} />
          {deciding && (
            <div className="flex flex-wrap items-start gap-2">
              <ControlHint k={canAct ? "entry.approve" : lock} disabled={!canAct}><button disabled={!canAct} onClick={() => onMark("approve")} className={`rounded bg-green-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-green-800 disabled:opacity-50 ${FOCUS}`}>
                Approve (a)
              </button></ControlHint>
              <ControlHint k={canAct ? "entry.reject" : lock} disabled={!canAct}><button disabled={!canAct} onClick={() => onMark("reject")} className={`rounded bg-red-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-red-800 disabled:opacity-50 ${FOCUS}`}>
                Reject (r)
              </button></ControlHint>
              {mark === "reject" && (
                <div className="w-full space-y-2">
                  <label className="block text-sm">
                    Why reject? (required, Escape cancels)
                    <textarea
                      ref={noteRef}
                      value={note}
                      maxLength={500}
                      rows={2}
                      onChange={(ev) => onNote(ev.target.value)}
                      onKeyDown={(ev) => {
                        if (ev.key === "Escape") onCancelReject();
                        else if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey) && noteSaved) onSaveNote();
                      }}
                      className={FIELD}
                    />
                  </label>
                  <ControlHint k={noteSaved ? "entry.saveNote" : "entry.saveNoteDisabled"} disabled={!noteSaved}><button disabled={!noteSaved} onClick={onSaveNote} className={`rounded border border-red-700 px-3 py-1.5 text-sm font-medium text-red-900 disabled:opacity-50 dark:text-red-200 ${FOCUS}`}>
                    Save rejection and continue
                  </button></ControlHint>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </li>
  );
}
