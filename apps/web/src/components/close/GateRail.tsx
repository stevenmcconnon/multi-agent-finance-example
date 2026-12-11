// The right rail (a sticky bottom bar on narrow screens): status tiles, the gate sentence saying what is needed next,
// decision progress, "Approve all remaining", the finishing action and key help. It decides nothing: the page passes it all.
import { useState } from "react";
import { ControlHint } from "@/components/Hint";
import Icon from "@/components/Icon";
import { decisionLine, type Tone } from "@/lib/close";
import type { Counts } from "@/lib/closeDecision";
import type { Gate, Tile } from "@/lib/closeGate";
import { BUTTON, EYEBROW, FOCUS } from "./styles";

const KEYS: [string, string][] = [["j", "open the next entry"], ["k", "open the previous entry"], ["a", "approve the open entry"], ["r", "reject it (a note is required)"], ["Esc", "cancel a rejection, or close a source"], ["Ctrl+Enter", "save the rejection note"]];
const TILE: Record<Tone, string> = {
  red: "bg-bad-soft text-bad ring-bad/30",
  amber: "bg-warn-soft text-warn ring-warn/30",
  blue: "bg-info-soft text-info ring-info/30",
  green: "bg-good-soft text-good ring-good/30",
  neutral: "bg-surface text-fg-muted ring-rule",
};
const GATE: Record<Tone, { box: string; icon: "check" | "alert" | "info" | "shield" }> = {
  green: { box: "border-good/30 bg-good-soft", icon: "check" },
  amber: { box: "border-warn/30 bg-warn-soft", icon: "shield" },
  red: { box: "border-bad/30 bg-bad-soft", icon: "alert" },
  blue: { box: "border-info/25 bg-info-soft", icon: "info" },
  neutral: { box: "border-rule bg-surface-muted", icon: "info" },
};

export type Pending = {
  counts: Counts;
  /** The preparer (or an unknown person) is looking: no decision controls at all. */
  locked: boolean;
  canAct: boolean;
  allOpened: boolean;
  openedText: string;
  busy: boolean;
  ready: boolean;
  empty: boolean;
};

type Props = {
  tiles: Tile[];
  gate: Gate;
  pending: Pending | null;
  onJump: (key: Tile["key"]) => void;
  onApproveRest: () => void;
  onSubmit: () => void;
  /** Offered after a decision left the close open: prepare the month again. */
  onRunAgain?: () => void;
  /** No close yet: nothing to say on a narrow screen, so the bottom bar is not drawn there. */
  idle?: boolean;
};

export default function GateRail({ tiles, gate, pending: p, onJump, onApproveRest, onSubmit, onRunAgain, idle }: Props) {
  const [help, setHelp] = useState(false);
  // the first reason that applies: busy, nothing left to approve, or an entry still unopened
  const approveAllWhy = p && (p.busy || !p.canAct ? "common.busy" : p.counts.decided === p.counts.total ? "decision.approveAllDone" : !p.allOpened ? "decision.approveAllOpen" : null);
  const g = GATE[gate.tone];
  const body = (p && !p.locked) || !!onRunAgain; // anything below the sentence
  const pct = p && p.counts.total ? Math.round((p.counts.decided / p.counts.total) * 100) : 0;
  return (
    <aside
      aria-label="Decision"
      className={`${idle ? "hidden @4xl:block" : ""} sticky bottom-0 z-10 -mx-4 border-t border-rule bg-surface/95 px-4 py-3 shadow-pop backdrop-blur sm:-mx-6 sm:px-6 @4xl:top-20 @4xl:bottom-auto @4xl:mx-0 @4xl:self-start @4xl:space-y-4 @4xl:border-0 @4xl:bg-transparent @4xl:p-0 @4xl:shadow-none @4xl:backdrop-blur-none sm:@4xl:mx-0 sm:@4xl:px-0`}
    >
      <div className="hidden @4xl:block">
        <p className={`${EYEBROW} mb-2`}>Status</p>
        <ul className="grid grid-cols-2 gap-2">
          {tiles.map((t) => {
            const body = (
              <>
                <span className="block text-2xl font-semibold leading-none tabular">{t.n}</span>
                <span className="mt-1.5 block text-xs font-medium">{t.label}</span>
              </>
            );
            const cls = `block w-full rounded-card p-3 text-left ring-1 ring-inset ${TILE[t.tone]}`;
            return (
              <li key={t.key}>
                {t.n ? (
                  <ControlHint k="summary.jump"><button aria-label={t.text} onClick={() => onJump(t.key)} className={`${cls} transition-shadow hover:shadow-card ${FOCUS}`}>{body}</button></ControlHint>
                ) : (
                  <div aria-label={t.text} className={`${cls} opacity-80`}>{body}</div>
                )}
              </li>
            );
          })}
        </ul>
      </div>

      <div className="@4xl:overflow-hidden @4xl:rounded-card @4xl:border @4xl:border-rule @4xl:bg-surface @4xl:shadow-card">
        <div className={`hidden gap-2.5 p-4 text-sm @4xl:flex ${g.box} ${body ? "border-b" : "border-0"}`}>
          <Icon name={g.icon} className="mt-0.5 h-4 w-4" />
          <div>
            <p className={EYEBROW}>Next step</p>
            <p aria-live="polite" className="mt-0.5 font-medium leading-snug text-fg">{gate.text}</p>
          </div>
        </div>
        <div className={`space-y-3 @4xl:p-4 ${body ? "" : "@4xl:hidden"}`}>
        {/* narrow: the sentence on its own line */}
        <p aria-live="polite" className="text-sm font-medium leading-snug @4xl:hidden">{gate.text}</p>

        {p && !p.locked && !p.empty && (
          <div className="hidden space-y-1.5 @4xl:block">
            <p className="text-xs font-medium">{p.busy ? "Posting…" : decisionLine(p.counts)}</p>
            <div role="progressbar" aria-label="Entries decided" aria-valuemin={0} aria-valuemax={p.counts.total} aria-valuenow={p.counts.decided} className="h-1.5 overflow-hidden rounded-full bg-surface-muted ring-1 ring-inset ring-rule">
              <div className="h-full rounded-full bg-accent transition-[width] duration-300 motion-reduce:transition-none" style={{ width: `${pct}%` }} />
            </div>
            {!p.allOpened && <p className="text-xs text-fg-muted">{p.openedText}</p>}
          </div>
        )}

        {p && !p.locked && (
          <div className="flex flex-wrap gap-2 @4xl:flex-col">
            <ControlHint k={!p.canAct ? "common.busy" : !p.ready ? "decision.submitNeeds" : "decision.submit"} disabled={!p.canAct || !p.ready}><button id="submit-decision" disabled={!p.canAct || !p.ready} onClick={onSubmit} className={`${BUTTON.primary} flex-1 @4xl:w-full`}>
              {p.empty ? "Confirm close with no entries" : "Submit decision"}
            </button></ControlHint>
            {!p.empty && <ControlHint k={approveAllWhy ?? "decision.approveAll"} disabled={!!approveAllWhy}><button disabled={!!approveAllWhy} onClick={onApproveRest} className={`${BUTTON.secondary} @4xl:w-full`}>
              Approve all remaining
            </button></ControlHint>}
          </div>
        )}

        {onRunAgain && (
          <ControlHint k="close.runAgain"><button onClick={onRunAgain} className={`${BUTTON.secondary} w-full`}>
            <Icon name="replay" className="h-4 w-4" />
            Run the close again
          </button></ControlHint>
        )}

        {p && !p.locked && !p.empty && (
          <div className="hidden border-t border-rule pt-3 @4xl:block">
            <ControlHint k="decision.help"><button aria-expanded={help} aria-controls="key-help" onClick={() => setHelp((h) => !h)} className={BUTTON.quiet}>
              <kbd className="rounded border border-rule px-1 font-sans text-[10px]">?</kbd>
              Keyboard shortcuts
            </button></ControlHint>
            {help && (
              <dl id="key-help" className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
                {KEYS.map(([k, d]) => (
                  <div key={k} className="contents">
                    <dt><kbd className="rounded border border-rule bg-surface-muted px-1.5 py-px font-sans text-[11px]">{k}</kbd></dt>
                    <dd className="text-fg-muted">{d}</dd>
                  </div>
                ))}
              </dl>
            )}
          </div>
        )}
        </div>
      </div>
    </aside>
  );
}
