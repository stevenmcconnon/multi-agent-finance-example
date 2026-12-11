import { useState } from "react";
import { decisionLine, type Counts } from "@/lib/close";

const FOCUS = "focus-visible:outline-2 focus-visible:outline-blue-600";
const KEYS: [string, string][] = [["j", "open the next entry"], ["k", "open the previous entry"], ["a", "approve the open entry"], ["r", "reject it (a note is required)"], ["Esc", "cancel a rejection, or close a source"], ["Ctrl+Enter", "save the rejection note"]];

/** The one place the decision is made: progress, "Approve all remaining" and "Submit decision" stay at the bottom of the screen
 * while a decision is pending. For the preparer it says why they cannot decide instead. */
export default function DecisionBar({ counts, locked, canAct, allOpened, openedText, busy, rightOffset, onApproveRest, onSubmit, ready }: {
  counts: Counts;
  locked: string | null;
  canAct: boolean;
  allOpened: boolean;
  openedText: string;
  busy: boolean;
  rightOffset: boolean;
  ready: boolean;
  onApproveRest: () => void;
  onSubmit: () => void;
}) {
  const [help, setHelp] = useState(false);
  return (
    <div role="region" aria-label="Decision" className={`fixed inset-x-0 bottom-0 z-[5] border-t border-neutral-300 bg-white/95 shadow-[0_-2px_8px_rgba(0,0,0,0.08)] backdrop-blur dark:border-neutral-700 dark:bg-neutral-900/95 ${rightOffset ? "sm:right-96" : ""}`}>
      <div className="mx-auto max-w-5xl space-y-2 px-4 py-2 text-sm">
        {help && (
          <dl id="key-help" className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 rounded border border-neutral-200 p-2 dark:border-neutral-700">
            {KEYS.map(([k, d]) => (
              <div key={k} className="contents">
                <dt><kbd className="rounded border px-1 font-mono text-xs">{k}</kbd></dt>
                <dd>{d}</dd>
              </div>
            ))}
          </dl>
        )}
        {locked ? (
          <p role="status" className="break-words text-amber-900 dark:text-amber-200">{locked}</p>
        ) : (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <div className="min-w-0 flex-1 basis-48">
              <p aria-live="polite" className="font-medium">{busy ? "Posting your decision. Waiting for the ledger…" : decisionLine(counts)}</p>
              {!allOpened && <p className="text-xs text-neutral-600 dark:text-neutral-400">{openedText}</p>}
              <p className="hidden text-xs text-neutral-600 lg:block dark:text-neutral-400">
                <kbd className="rounded border px-1">j</kbd>/<kbd className="rounded border px-1">k</kbd> move · <kbd className="rounded border px-1">a</kbd> approve · <kbd className="rounded border px-1">r</kbd> reject
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button disabled={!canAct || !allOpened || counts.decided === counts.total} onClick={onApproveRest} className={`rounded border border-green-700 px-3 py-1.5 font-medium text-green-900 disabled:opacity-50 dark:text-green-200 ${FOCUS}`}>
                Approve all remaining
              </button>
              <button id="submit-decision" disabled={!canAct || !ready} onClick={onSubmit} className={`rounded bg-blue-700 px-4 py-1.5 font-medium text-white hover:bg-blue-800 disabled:opacity-50 ${FOCUS}`}>
                Submit decision
              </button>
              <button aria-expanded={help} aria-controls="key-help" aria-label="Keyboard shortcuts" onClick={() => setHelp((h) => !h)} className={`rounded border border-neutral-400 px-2 py-1.5 font-medium ${FOCUS}`}>
                ?
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
