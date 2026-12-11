// What the source panel shows for a figure, finding, entry or explanation, as pure functions over the server's records.
// It builds evidence rows only; status wording, refusals and triage live in close.ts.
import { drCr, usd } from "./money.ts";
import type { Attention, Balance, Citation, CloseEntry, CloseFinding, Commentary, Variance, WorthALook } from "./schemas/index.ts";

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
