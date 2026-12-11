// The controller's screen wording, as pure functions: triage, status and result text, refusals. The decision itself lives in closeDecision.ts.
// What a figure's source panel shows lives in closeSources.ts.
import { usd } from "./money.ts";
import type { Counts, Marks, Notes } from "./closeDecision.ts";
import type { CloseEntry, CloseFinding, CloseOutcome, CloseReport, Commentary, Release } from "./schemas/index.ts";

export type CloseView = { findings: CloseFinding[]; entries: CloseEntry[]; commentary: Commentary[] };

/** The package carries only timing and needs-a-person findings; a report carries every finding. */
export function viewOf(o: CloseOutcome): CloseView | null {
  if (o.package) return { findings: [...o.package.needs_a_person, ...o.package.timing], entries: o.package.entries, commentary: o.package.commentary };
  if (o.report) return { findings: o.report.findings, entries: o.report.entries, commentary: o.report.commentary };
  return null;
}

/** Triage order: blockers, then the entries to approve, a person, timing, explanations. A blocker is listed once. */
export function triage(v: CloseView) {
  const rest = v.findings.filter((f) => f.level !== "blocker");
  return {
    blockers: v.findings.filter((f) => f.level === "blocker"),
    entries: v.entries,
    people: rest.filter((f) => f.treatment === "human"),
    timing: rest.filter((f) => f.treatment === "timing"),
    explanations: v.commentary,
  };
}

// ---- what the newer agents add ----
export const YEAR_END_SOURCE = "year_end_closing:"; // `source` of the year-end closing entry (close/year_end.py)
export const isYearEndEntry = (e: CloseEntry) => e.source.startsWith(YEAR_END_SOURCE);

/** The year-end entry is the largest of the year and its own approval, so it never reads like an ordinary entry. */
export const entryHeading = (e: CloseEntry) => (isYearEndEntry(e) ? "Year-end closing entry — second approval" : e.memo);

const QUOTE_MAX = 300;
/** A remembered explanation is stored with its figures and dates masked (close/memory/patterns.py `mask_figures`). */
export const isMasked = (text: string) => /\[earlier (?:figure|date)\]/.test(text);
/** Remembered text came from a person's note: shown cut to length, as plain text in quotation marks, never as markup. */
const quoted = (text: string) => (text.length > QUOTE_MAX ? `${text.slice(0, QUOTE_MAX)}…` : text);

/** What earlier closes remember about an entry's pattern: an "approved N times before" chip and quoted notes. */
export function earlierNotes(e: CloseEntry) {
  const m = e.from_earlier_closes;
  return {
    chip: m?.approved_before?.label ?? null,
    notes: (m?.rejected_before ?? []).map((r) => ({ who: r.decided_by, when: r.decided_on, period: r.period, quote: quoted(r.note), label: r.remembered_as })),
  };
}

export const explanationNotes = (c: Commentary) => c.from_earlier_closes.map((x) => ({ who: x.decided_by, when: x.decided_on, period: x.period, quote: quoted(x.text) }));

/** Result footer: the code's version, and the rollout cohort when the run was assigned one. */
export function releaseLine(agentVersion: string | undefined, release: Release | null | undefined): string | null {
  const parts = [agentVersion && `Agent version ${agentVersion}`, release && `release ${release.version} (${[release.cohort, release.reason].filter(Boolean).join(", ")})`];
  return parts.filter(Boolean).join(" · ") || null;
}

// [short phrase for a banner, full sentence for the page]. The codes are the ledger's stable ones (close/ledger.py, graph.py).
const REFUSALS: Record<string, [string, string]> = {
  separation_of_duties: ["the same person prepared and approved it", "The same person prepared and approved this entry, and the ledger does not allow that. A different approver must approve it."],
  forbidden: ["your role may not approve it", "Your role is not permitted to approve or post entries."],
  period_closed: ["the period is already closed", "The period is already closed, so nothing more can be posted to it."],
  open_drafts: ["draft entries remain", "The period cannot close while draft entries remain. Post or resolve each draft, then close again."],
  year_end_closing_required: [
    "the year-end closing entry is required first",
    "This period ends the fiscal year, so it cannot close until the year's income and expense balances are closed to retained earnings. Approve the adjusting entries, then run the close for this period again: the closing entry is proposed as its own second approval.",
  ],
  not_in_package: ["it was not in the package that was reviewed", "This entry was not in the package that was reviewed, so it was not posted."],
  not_found: ["the ledger has no such entry", "The ledger has no record of this entry."],
  not_permitted_to_decide: ["your role may not decide on a close", "Your role is not permitted to decide on a close. Switch to an approver."],
  preparer_cannot_decide: ["the preparer cannot decide on their own close", "You prepared this close, so you cannot approve or confirm it. A different approver must decide."],
  invalid_decision: ["the decision was not valid", "The server did not accept that decision. Reload the close and review the entries again."],
};
const refusalOf = (reason: string) => Object.entries(REFUSALS).find(([code]) => reason.includes(code));
/** A refusal code from the ledger or a tool, in plain words; any other reason is shown as it is. */
export const refusalText = (reason: string) => refusalOf(reason)?.[1][1] ?? reason;
/** One posted entry's outcome: plain words with the ledger's code kept for small print. */
export const outcomeWords = (error?: string | null) => {
  const hit = error ? refusalOf(error) : undefined;
  return { code: hit?.[0] ?? error ?? "unknown", words: hit?.[1][1] ?? error ?? "The ledger refused it." , short: hit?.[1][0] ?? error ?? "the ledger refused it" };
};

// ---- the summary, the decision bar, the entry rows ----
export type Tone = "red" | "amber" | "green" | "blue" | "neutral";
export const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** The status in the month list's words (closeGate.ts `periodBadge`): something that blocks the close leads. Who must act is the gate's sentence. */
export function statusPill(status: string, blockers: number): { label: string; tone: Tone } {
  if (status === "failed") return { label: "Failed", tone: "red" };
  if (status === "blocked" || (status === "awaiting_approval" && blockers > 0)) return { label: "Blocked", tone: "red" };
  if (status === "closed") return { label: "Closed", tone: "green" };
  if (status === "open") return { label: "Open", tone: "amber" };
  if (status === "awaiting_approval") return { label: "Awaiting approval", tone: "blue" };
  return { label: status.replaceAll("_", " "), tone: "neutral" };
}

export type SummaryCount = { key: "blockers" | "entries" | "people" | "timing"; n: number; text: string };
/** The four counts. A blocker count above zero goes first; at zero it sits third, as a plain line, because no section exists for it. */
export function summaryCounts(t: ReturnType<typeof triage>, pending: boolean): SummaryCount[] {
  const n = (k: keyof typeof t) => t[k].length;
  const counts: SummaryCount[] = [
    { key: "blockers", n: n("blockers"), text: plural(n("blockers"), "blocking issue", "blocking issues") },
    { key: "entries", n: n("entries"), text: `${plural(n("entries"), "entry", "entries")} ${pending ? "to approve" : "in the close"}` },
    { key: "people", n: n("people"), text: `${n("people")} ${n("people") === 1 ? "needs" : "need"} review` },
    { key: "timing", n: n("timing"), text: plural(n("timing"), "timing item", "timing items") },
  ];
  const [blockers, ...rest] = counts;
  return blockers.n > 0 ? counts : [rest[0], rest[1], blockers, rest[2]];
}

export const decisionLine = (c: Counts) => `${c.decided} of ${c.total} decided${c.decided ? ` · ${c.approved} approved · ${c.rejected} rejected` : ""}`;

const NOTE_CHIP_MAX = 40;
/** The chip on an entry row: opened or not, then the decision. A rejection with no note yet says so. */
export function entryState(id: string, opened: ReadonlySet<string>, marks: Marks, notes: Notes): { label: string; tone: Tone } {
  if (marks[id] === "approve") return { label: "Approved", tone: "green" };
  if (marks[id] === "reject") {
    const note = notes[id]?.trim() ?? "";
    return { label: note ? `Rejected — ${note.length > NOTE_CHIP_MAX ? `${note.slice(0, NOTE_CHIP_MAX)}…` : note}` : "Rejected — note needed", tone: "red" };
  }
  return opened.has(id) ? { label: "Opened", tone: "blue" } : { label: "Not opened", tone: "neutral" };
}

// ---- words and dates ----
const UTC_DATE = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
const UTC_MONTH = new Intl.DateTimeFormat("en-US", { month: "long", year: "numeric", timeZone: "UTC" });
/** "2026-11-30" -> "Nov 30, 2026". UTC on purpose: a calendar date must never slip a day with the reader's time zone. */
export const longDate = (iso: string) => (/^\d{4}-\d{2}-\d{2}$/.test(iso) ? UTC_DATE.format(new Date(`${iso}T00:00:00Z`)) : iso);
/** "2026-11" -> "November 2026". */
export const periodLabel = (period: string) => (/^\d{4}-\d{2}$/.test(period) ? UTC_MONTH.format(new Date(`${period}-01T00:00:00Z`)) : period);

export const LEVEL_LABEL: Record<CloseFinding["level"], string> = { blocker: "Blocking issue", confirm: "Needs your confirmation", info: "For information" };

const FINDING_WORDS: Record<string, string> = {
  deposit_in_transit: "deposit not yet at the bank",
  outstanding_check: "check not yet cleared",
  amount_mismatch: "difference between the books and the bank",
  bank_fee: "bank fee not in the books",
  unposted_invoice: "invoice not yet in the ledger",
  prepaid_reclass: "to move to prepaid expenses",
};
/** A finding's amount as a magnitude with words, never a bare minus: "$1,200.00 check not yet cleared". */
export const findingAmount = (f: CloseFinding) => ({ amount: usd(Math.abs(f.amount_cents)), words: FINDING_WORDS[f.kind] ?? f.kind.replaceAll("_", " ") });

/** An explanation's text as one sentence per line, each with the [n] markers that followed it. */
export function explanationLines(text: string): { text: string; markers: number[] }[] {
  const parts = text.split(/\s*\[(\d+)\]\s*/); // sentence, marker, sentence, marker, ... [tail]
  const lines: { text: string; markers: number[] }[] = [];
  for (let i = 0; i < parts.length; i += 2) {
    const sentence = parts[i].trim();
    const marker = parts[i + 1] === undefined ? [] : [Number(parts[i + 1])];
    if (sentence) lines.push({ text: sentence, markers: marker });
    else if (lines.length) lines[lines.length - 1].markers.push(...marker);
  }
  return lines;
}

/** The result banner after a decision: what happened first, then what to do. */
export function resultBanner(r: CloseReport): { tone: Tone; title: string; next: string } {
  const ok = r.posted.filter((p) => p.ok).length;
  const refused = r.posted.filter((p) => !p.ok);
  if (r.status === "closed") return { tone: "green", title: `Closed — ${ok} of ${r.entries.length} entries posted`, next: "Nothing more to do for this period." };
  if (r.status === "failed" || r.status === "blocked")
    return { tone: "red", title: `${r.status === "failed" ? "Failed" : "Blocked"} — ${refusalText(r.reason || r.errors.join("; ")) || "no reason was given"}`, next: "A person must resolve this before the close can run again." };
  const left = r.entries.filter((e) => !r.posted.some((p) => p.id === e.id)).length;
  const why = [
    refused.length && `${plural(refused.length, "entry", "entries")} refused: ${outcomeWords(refused[0].error).short}`,
    left && `${plural(left, "entry", "entries")} not approved`,
  ].filter(Boolean).join("; ");
  return { tone: "amber", title: `Open — ${why || refusalText(r.reason)}`, next: "Resolve those entries in the ledger, then run the close again. Entries that posted stay posted." };
}

/** The chip on an entry of a finished close: posted, refused by the ledger, rejected with a reason, or never approved. */
export function postedState(report: CloseReport | undefined, id: string): { label: string; tone: Tone } {
  const p = report?.posted.find((x) => x.id === id);
  if (p) return p.ok ? { label: "Posted", tone: "green" } : { label: "Refused", tone: "red" };
  if (report?.entries.find((e) => e.id === id)?.rejection_note) return { label: "Rejected: still a draft", tone: "red" }; // as the result banner says
  return { label: "Not posted: still a draft", tone: "amber" };
}
