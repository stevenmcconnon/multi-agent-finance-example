// The close's side panel in words, as pure functions: the one sentence saying what is needed next, the four status tiles and
// a month's state badge. It decides nothing: the rules are closeDecision.ts (marks, separation of duties) and close.ts (triage).
import { plural, resultBanner, summaryCounts, type SummaryCount, type Tone, type triage } from "./close.ts";
import { decisionCounts, isDecided, type Marks, type Notes } from "./closeDecision.ts";
import type { CloseReport, PeriodState } from "./schemas/index.ts";

export type Gate = { tone: Tone; text: string };
/** "alice" -> "Alice": a user id as a name in a sentence. */
export const personName = (id: string) => id.charAt(0).toUpperCase() + id.slice(1);

type Pending = {
  me?: string;
  preparedBy: string;
  /** A person who may decide instead, when the screen can switch to them (the demo's persona switcher). */
  switchTo?: string | null;
  blockers: number;
  ids: string[];
  marks: Marks;
  notes: Notes;
  posting: boolean;
};

/** What a close waiting for approval needs next, in one sentence, first reason first. */
export function pendingGate({ me, preparedBy, switchTo, blockers, ids, marks, notes, posting }: Pending): Gate {
  if (posting) return { tone: "blue", text: "Posting your decision. Waiting for the ledger…" };
  if (!me) return { tone: "amber", text: "We could not confirm who is signed in, so approval is locked. Reload the page." };
  if (me === preparedBy) {
    const to = switchTo && switchTo !== me ? ` Switch to ${personName(switchTo)}.` : "";
    return { tone: "amber", text: `${personName(preparedBy)} prepared this close, so another approver must decide.${to}` };
  }
  if (blockers) return { tone: "red", text: `${plural(blockers, "item blocks", "items block")} the close. A person must resolve ${blockers === 1 ? "it" : "them"} first.` };
  if (!ids.length) return { tone: "blue", text: "Nothing to approve. Confirm to close the period with no entries." };
  const c = decisionCounts(ids, marks, notes);
  const noReason = ids.filter((id) => marks[id] === "reject" && !isDecided(id, marks, notes)).length;
  if (noReason) return { tone: "amber", text: `Add a reason to ${noReason === 1 ? "the rejected entry" : `the ${noReason} rejected entries`} to submit.` };
  const left = c.total - c.decided;
  if (left) return { tone: "blue", text: `Decide the ${left === c.total ? plural(left, "entry", "entries") : `${left} remaining ${left === 1 ? "entry" : "entries"}`} to submit.` };
  return { tone: "green", text: `Ready to submit: ${c.approved} approved, ${c.rejected} rejected.` };
}

/** After the decision: closed, or what must happen before the close can run again. */
export const reportGate = (r: CloseReport): Gate =>
  r.status === "closed" ? { tone: "green", text: "Closed. Nothing more to do for this period." } : { tone: resultBanner(r).tone, text: resultBanner(r).next };

export type Tile = SummaryCount & { label: string; tone: Tone };
const LABEL: Record<SummaryCount["key"], string> = { entries: "To approve", people: "Need a person", blockers: "Block the close", timing: "Timing items" };

/** The four status tiles, in summaryCounts' order; a count above zero takes its colour, zero stays quiet. */
export function statusTiles(t: ReturnType<typeof triage>, pending: boolean): Tile[] {
  const tone: Record<SummaryCount["key"], Tone> = { blockers: "red", people: "amber", entries: pending ? "blue" : "neutral", timing: "neutral" };
  return summaryCounts(t, pending).map((c) => ({ ...c, label: c.key === "entries" && !pending ? "Entries" : LABEL[c.key], tone: c.n ? tone[c.key] : "neutral" }));
}

const STATE: Record<PeriodState, { label: string; tone: Tone }> = {
  not_started: { label: "Not started", tone: "neutral" },
  awaiting_approval: { label: "Awaiting approval", tone: "blue" },
  open: { label: "Open", tone: "amber" },
  closed: { label: "Closed", tone: "green" },
};
/** A close's status as the period list words it; null when the API did not say. */
export function periodBadge(state: string | undefined | null) {
  if (!state) return null;
  if (state === "blocked" || state === "failed") return { label: state === "failed" ? "Failed" : "Blocked", tone: "red" as Tone };
  return STATE[state as PeriodState] ?? null;
}
