// One proposed journal entry as a card: its reason, then (opened) the journal, memory of earlier closes, its source and
// approve/reject. It holds no decision state: marks, notes, selection and focus belong to the page, which passes them in.
import Chip from "@/components/Chip";
import { ControlHint, PassiveHint } from "@/components/Hint";
import Icon from "@/components/Icon";
import type { HintKey } from "@/lib/hints";
import { earlierNotes, entryHeading, isYearEndEntry, type Tone } from "@/lib/close";
import { entrySource, type Source } from "@/lib/closeSources";
import { useEngineering } from "@/lib/engineering";
import { usd, lineTotals } from "@/lib/money";
import type { CloseEntry, CloseFinding } from "@/lib/schemas";
import JournalTable from "./JournalTable";
import Remembered from "./Remembered";
import { BUTTON, FIELD, FOCUS } from "./styles";

const STATE: Record<Tone, HintKey> = { neutral: "state.neutral", blue: "state.blue", green: "state.green", red: "state.red", amber: "state.amber" };
const EDGE: Record<Tone, string> = { green: "before:bg-good", red: "before:bg-bad", amber: "before:bg-warn", blue: "before:bg-accent", neutral: "before:bg-transparent" };

type Props = {
  entry: CloseEntry;
  index: number;
  open: boolean;
  /** True while a decision is pending: the header is a button and the approve/reject controls show. */
  deciding: boolean;
  active: boolean;
  state: { label: string; tone: Tone };
  findings: CloseFinding[];
  accounts: Record<string, string>;
  mark?: "approve" | "reject";
  note: string;
  noteSaved: boolean;
  canAct: boolean;
  /** The viewer can never decide this close (they prepared it): the journal and source only, no approve or reject. */
  viewOnly: boolean;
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

const Key = ({ char }: { char: string }) => <kbd aria-hidden className="hidden rounded border border-current/30 px-1 font-sans text-[10px] font-medium opacity-70 sm:inline">{char}</kbd>;

export default function CloseEntryCard({ entry: e, index, open, deciding, active, state, findings, accounts, mark, note, noteSaved, canAct, viewOnly, lock, noteRef, onSelect, onShow, onMark, onNote, onCancelReject, onSaveNote }: Props) {
  const engineering = useEngineering();
  const total = lineTotals(e.lines);
  const memory = earlierNotes(e);
  const showSource = (el: HTMLElement) => onShow(entrySource(e, findings), el);
  const decided = state.tone === "green" || state.tone === "red" || state.tone === "amber";
  const edge = deciding && active && !decided ? "blue" : decided ? state.tone : "neutral";
  return (
    <li
      className={`relative min-w-0 scroll-mt-24 overflow-hidden rounded-card border bg-surface shadow-card before:absolute before:inset-y-0 before:left-0 before:w-1 ${EDGE[edge]} ${deciding && active ? "border-accent/60 ring-2 ring-accent/15" : "border-rule"}`}
    >
      <ControlHint k={deciding ? "entry.row" : "entry.rowDone"} disabled={!deciding} className="w-full">
        <button id={`entry-${e.id}`} aria-expanded={open} disabled={!deciding} onClick={onSelect} className={`flex w-full items-start gap-3 px-4 pt-3.5 pb-1 text-left disabled:cursor-default ${FOCUS}`}>
          <span aria-hidden className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold tabular ${state.tone === "green" ? "bg-good text-on-accent" : state.tone === "red" ? "bg-bad text-on-accent" : "bg-surface-muted text-fg-muted ring-1 ring-rule"}`}>
            {state.tone === "green" ? <Icon name="check" className="h-3.5 w-3.5" /> : state.tone === "red" ? <Icon name="plus" className="h-3.5 w-3.5 rotate-45" /> : index + 1}
          </span>
          <span className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-3 gap-y-1">
            {isYearEndEntry(e) && <Chip tone="blue" hint="entry.yearEnd" passive className="basis-full">{entryHeading(e)}</Chip>}
            <span className="min-w-0 flex-1 basis-48 break-words font-semibold leading-snug">{e.memo}</span>
            <PassiveHint k="entry.amount" className="text-[15px] font-semibold tabular">{usd(total.debit)}</PassiveHint>
          </span>
          {deciding && <Icon name="chevron" className={`mt-1 h-4 w-4 text-fg-muted transition-transform ${open ? "" : "-rotate-90"}`} />}
        </button>
      </ControlHint>
      <div className="flex flex-wrap items-center gap-2 pl-13 pr-4 pb-3 text-sm">
        {decided ? <Chip tone={state.tone} hint={STATE[state.tone]} passive>{state.label}</Chip> : <PassiveHint k={STATE[state.tone]} className="text-xs text-fg-muted">{state.label}</PassiveHint>}
        {memory.chip && <Chip tone="neutral" hint="entry.memory" passive>{memory.chip}</Chip>}
        {engineering && <span className="font-mono text-xs text-fg-muted">{e.id}</span>}
        {e.why && <p className={`basis-full break-words text-fg-muted ${open ? "" : "line-clamp-2"}`}>{e.why}</p>}
      </div>
      {open && (
        <div className="space-y-3 border-t border-rule px-4 py-3.5 sm:pl-13">
          <JournalTable lines={e.lines} balances={e.balances} accounts={accounts} onFigure={showSource} />
          {memory.notes.map((n) => <Remembered key={`${n.period}-${n.quote}`} verb="rejected" {...n} />)}
          <div className="flex flex-wrap items-center gap-2">
            <ControlHint k="entry.source"><button onClick={(ev) => showSource(ev.currentTarget)} className={BUTTON.quiet}>
              <Icon name="docs" className="h-3.5 w-3.5" />
              Source record{e.finding ? `: ${e.finding.kind.replaceAll("_", " ")}` : ""}
            </button></ControlHint>
            {deciding && !viewOnly && (
              <div className="ml-auto flex flex-wrap items-center gap-2">
                <ControlHint k={canAct ? "entry.reject" : lock} disabled={!canAct}><button aria-pressed={mark === "reject"} disabled={!canAct} onClick={() => onMark("reject")} className={`${BUTTON.reject} ${mark === "reject" ? "bg-bad-soft ring-2 ring-bad/30" : ""}`}>
                  Reject <Key char="r" />
                </button></ControlHint>
                <ControlHint k={canAct ? "entry.approve" : lock} disabled={!canAct}><button aria-pressed={mark === "approve"} disabled={!canAct} onClick={() => onMark("approve")} className={`${BUTTON.approve} ${mark === "approve" ? "ring-2 ring-good/40 ring-offset-1 ring-offset-surface" : ""}`}>
                  {mark === "approve" && <Icon name="check" className="h-4 w-4" />}
                  Approve <Key char="a" />
                </button></ControlHint>
              </div>
            )}
          </div>
          {deciding && !viewOnly && mark === "reject" && (
            <div className="space-y-2 rounded-lg border border-bad/30 bg-bad-soft/50 p-3">
              <label className="block text-sm font-medium">
                Why reject this entry? <span className="font-normal text-fg-muted">Required. Escape cancels.</span>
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
              <div className="flex justify-end">
                <ControlHint k={noteSaved ? "entry.saveNote" : "entry.saveNoteDisabled"} disabled={!noteSaved}><button disabled={!noteSaved} onClick={onSaveNote} className={BUTTON.secondary}>
                  Save rejection and continue
                </button></ControlHint>
              </div>
            </div>
          )}
        </div>
      )}
    </li>
  );
}
