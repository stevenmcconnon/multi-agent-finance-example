// The controller's screen, as pure functions: what to show first, what may be clicked, what a decision is.
import { drCr, usd } from "./money.ts";
import type { Attention, Balance, Citation, CloseEntry, CloseFinding, CloseOutcome, CloseReport, Commentary, Release, Variance, WorthALook } from "./schemas.ts";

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

// ---- the decision ----
export type Marks = Record<string, "approve" | "reject">;
export type Notes = Record<string, string>;

/** Small, honest friction against rubber-stamping: "approve all remaining" waits until every entry was opened. */
export const allOpened = (ids: string[], opened: ReadonlySet<string>) => ids.every((id) => opened.has(id));

/** A rejection counts only with a note. */
export const isDecided = (id: string, marks: Marks, notes: Notes) =>
  marks[id] === "approve" || (marks[id] === "reject" && !!notes[id]?.trim());

export const readyToSubmit = (ids: string[], marks: Marks, notes: Notes) => ids.length > 0 && ids.every((id) => isDecided(id, marks, notes));

/** A clean month reaches the approver with no entries: confirming that is the whole decision, and it can be submitted at once. */
export const canSubmit = (ids: string[], marks: Marks, notes: Notes) => ids.length === 0 || readyToSubmit(ids, marks, notes);

export const approveRemaining = (ids: string[], marks: Marks, notes: Notes): Marks => {
  const next = { ...marks };
  for (const id of ids) if (!isDecided(id, marks, notes)) next[id] = "approve";
  return next;
};

export function buildDecision(ids: string[], marks: Marks, notes: Notes) {
  const approved = ids.filter((id) => marks[id] === "approve");
  const rejected = Object.fromEntries(ids.filter((id) => marks[id] === "reject").map((id) => [id, notes[id].trim()]));
  return { approved, rejected };
}

/** Shown before the click; the server refuses it too: close/service.py before the graph resumes, then the ledger. */
export const separationBlock = (userId: string | undefined, preparedBy: string) =>
  userId && userId === preparedBy ? `${userId} prepared these entries, so someone else must approve them (separation of duties).` : null;

// ---- every figure opens its source ----
export type Source = { title: string; summary?: string; rows: [string, string][]; citations?: Citation[]; first?: number };

/** Nested evidence as label/value rows; a key ending `_cents` is money. */
export function evidenceRows(value: unknown, path = ""): [string, string][] {
  if (value !== null && typeof value === "object") {
    return Object.entries(value).flatMap(([k, v]) => evidenceRows(v, path ? `${path} › ${k}` : k));
  }
  const isMoney = path.endsWith("_cents") && typeof value === "number";
  return [[path.replaceAll("_", " "), isMoney ? usd(value) : value === null ? "none" : String(value)]];
}

export const findingSource = (f: CloseFinding): Source => ({ title: f.kind.replaceAll("_", " "), summary: f.summary, rows: evidenceRows(f.evidence) });

/** "6900 Bank fees", or the bare number when the chart gave no name. */
export const accountLabel = (account: string, names: Record<string, string>) => (names[account] ? `${account} ${names[account]}` : account);

/** The server's before -> after for one touched account; the client only formats the cents. */
export const balanceText = (b: Balance) => `${drCr(b.before_cents)} → ${drCr(b.after_cents)}`;

/** The entry's own finding carries its evidence (the guarded copy); the findings list is the fallback. */
export function entrySource(e: CloseEntry, findings: CloseFinding[]): Source {
  const name = (a: string) => accountLabel(a, Object.fromEntries(e.balances.map((b) => [b.account, b.name])));
  const lines = e.lines.map((l): [string, string] => [`${name(l.account)} ${l.debit_cents ? "debit" : "credit"}`, usd(l.debit_cents || l.credit_cents)]);
  const balances = e.balances.map((b): [string, string] => [`${name(b.account)} before → after`, balanceText(b)]);
  const evidence = e.finding?.evidence ?? findings.find((f) => f.id === e.source)?.evidence;
  return {
    title: e.memo,
    summary: e.why,
    rows: [...lines, ...balances, ...(evidence ? evidenceRows(evidence) : [["source finding", `${e.source} (its evidence record is not in the package)`] as [string, string]])],
  };
}

export const SUGGESTION = "A model's suggestion for where to look first. It changes no entry, figure or status.";

/** Why a model ranked this item: its reasons are computed from the books and the entity's history, never written by a model. */
export const attentionSource = (title: string, a: Attention): Source => ({
  title,
  summary: SUGGESTION,
  rows: [["score", a.score.toFixed(2)], ["percentile of its history", String(a.percentile)], ...a.reasons.map((r): [string, string] => ["reason", r])],
});

export function worthSource(item: WorthALook["items"][number], scorer: WorthALook["scorer"]): Source {
  const s = attentionSource(`${item.account} ${item.date} ${drCr(item.amount_cents)}`, item.attention);
  const fitted: [string, string][] = scorer ? [["scorer", `${scorer.name} ${scorer.version}`], ["fitted on", `${scorer.history_lines} lines, ${scorer.history_source}`], ["history hash", scorer.history_hash]] : [];
  return { ...s, rows: [...s.rows, ...fitted] };
}

export const varianceSource = (v: Variance): Source => ({ title: `${v.account} ${v.name}`, rows: evidenceRows(v) });

/** All of an explanation's sources, or just source [n] when a marker in its text was clicked. */
export const commentarySource = (c: Commentary, names: Record<string, string>, n?: number): Source =>
  n && c.citations[n - 1]
    ? { title: `Source [${n}] for ${accountLabel(c.account, names)}`, rows: [], citations: [c.citations[n - 1]], first: n }
    : { title: `Explanation for ${accountLabel(c.account, names)}`, rows: [], citations: c.citations };

/** The accounts the entries touch, in account order. */
export const touchedAccounts = (entries: CloseEntry[]) => [...new Set(entries.flatMap((e) => e.lines.map((l) => l.account)))].sort();

/** The posted lines behind an account's adjusted balance. */
export function accountSource(account: string, entries: CloseEntry[], before: number, after: number): Source {
  const rows = entries
    .filter((e) => e.status === "posted")
    .flatMap((e) => e.lines.filter((l) => l.account === account).map((l): [string, string] => [e.memo, `${l.debit_cents ? "debit" : "credit"} ${usd(l.debit_cents || l.credit_cents)}`]));
  return { title: `${account} after posting`, summary: `Adjusted balance ${drCr(after)} = the unadjusted ${drCr(before)} plus these posted lines.`, rows };
}

// ---- what the newer agents add ----
export const YEAR_END_SOURCE = "year_end_closing:"; // `source` of the year-end closing entry (close/year_end.py)
export const isYearEndEntry = (e: CloseEntry) => e.source.startsWith(YEAR_END_SOURCE);

/** The year-end entry is the largest of the year and its own approval, so it never reads like an ordinary entry. */
export const entryHeading = (e: CloseEntry) => (isYearEndEntry(e) ? "Year-end closing entry — second approval" : e.memo);

const QUOTE_MAX = 300;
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

/** The status in plain words with a tone. Something that blocks the close leads; the preparer is told to wait for another approver. */
export function statusPill(status: string, blockers: number, preparerLocked: boolean): { label: string; tone: Tone } {
  if (status === "failed") return { label: "Failed", tone: "red" };
  if (status === "blocked" || (status === "awaiting_approval" && blockers > 0)) return { label: "Blocked", tone: "red" };
  if (status === "closed") return { label: "Closed", tone: "green" };
  if (status === "open") return { label: "Open — needs attention", tone: "amber" };
  if (status === "awaiting_approval") return preparerLocked ? { label: "Waiting for another approver", tone: "amber" } : { label: "Waiting for your approval", tone: "blue" };
  return { label: status.replaceAll("_", " "), tone: "neutral" };
}

export type SummaryCount = { key: "blockers" | "entries" | "people" | "timing"; n: number; text: string };
/** The four counts. A blocker count above zero goes first; at zero it sits third, as a plain line, because no section exists for it. */
export function summaryCounts(t: ReturnType<typeof triage>, pending: boolean): SummaryCount[] {
  const n = (k: keyof typeof t) => t[k].length;
  const counts: SummaryCount[] = [
    { key: "blockers", n: n("blockers"), text: `${n("blockers")} ${n("blockers") === 1 ? "blocks" : "block"} the close` },
    { key: "entries", n: n("entries"), text: `${plural(n("entries"), "entry", "entries")} ${pending ? "to approve" : "in the close"}` },
    { key: "people", n: n("people"), text: `${n("people")} ${n("people") === 1 ? "needs" : "need"} a person` },
    { key: "timing", n: n("timing"), text: plural(n("timing"), "timing item", "timing items") },
  ];
  const [blockers, ...rest] = counts;
  return blockers.n > 0 ? counts : [rest[0], rest[1], blockers, rest[2]];
}

export type Counts = { total: number; decided: number; approved: number; rejected: number };
export function decisionCounts(ids: string[], marks: Marks, notes: Notes): Counts {
  const approved = ids.filter((id) => marks[id] === "approve").length;
  const rejected = ids.filter((id) => marks[id] === "reject" && isDecided(id, marks, notes)).length;
  return { total: ids.length, decided: approved + rejected, approved, rejected };
}
export const decisionLine = (c: Counts) => `${c.decided} of ${c.total} decided${c.decided ? ` · ${c.approved} approved · ${c.rejected} rejected` : ""}`;

/** The first undecided entry after `from`, wrapping round; never `from` itself. */
export function nextUndecided(ids: string[], from: number, marks: Marks, notes: Notes): string | null {
  for (let k = 1; k < ids.length; k++) {
    const id = ids[(from + k) % ids.length];
    if (!isDecided(id, marks, notes)) return id;
  }
  return null;
}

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

export const LEVEL_LABEL: Record<CloseFinding["level"], string> = { blocker: "Blocks the close", confirm: "Needs your confirmation", info: "For information" };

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
  return { tone: "amber", title: `Still open — ${why || refusalText(r.reason)}`, next: "Resolve those entries in the ledger, then run the close again. Entries that posted stay posted." };
}

/** The chip on an entry of a finished close: posted, refused by the ledger, or never approved. */
export function postedState(report: CloseReport | undefined, id: string): { label: string; tone: Tone } {
  const p = report?.posted.find((x) => x.id === id);
  if (p) return p.ok ? { label: "Posted", tone: "green" } : { label: "Refused", tone: "red" };
  return { label: "Not posted: still a draft", tone: "amber" };
}
