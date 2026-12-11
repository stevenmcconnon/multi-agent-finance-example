// What each agent did for one close, for the engineering drawer, read only from what the API returned (docs/CLOSE.md
// section on the graph). Pure: no React. It never infers work the payload does not show; a step with nothing to report says so.
import { plural } from "./close.ts";
import type { CloseEntry, CloseFinding, ClosePackage, CloseReport, Commentary } from "./schemas/index.ts";

export type AgentStep = { agent: string; kind: "code" | "model" | "person"; did: string[] };

const words = (kind: string) => kind.replaceAll("_", " ");
const isPrepaid = (e: CloseEntry) => (e.finding?.kind ?? e.source.split(":")[0]) === "prepaid_reclass";
const kinds = (list: string[]) => [...new Set(list)].map(words).join(", ");

function explained(c: Commentary[]) {
  if (!c.length) return "No variance needed a written explanation.";
  const held = c.filter((x) => !x.grounded).length;
  const models = [...new Set(c.map((x) => x.verifier_model).filter(Boolean))].join(", ");
  return `Wrote ${plural(c.length, "variance explanation", "variance explanations")}: ${c.length - held} passed the check against the books, ${held} withheld${models ? ` (checked by ${models})` : ""}.`;
}

/** Reconciler, Analyst, Preparer, Reviewer, Controller, in graph order, for a package under review or a final report. */
export function agentSteps(pkg: ClosePackage | undefined, report: CloseReport | undefined): AgentStep[] {
  const src = pkg ?? report;
  if (!src) return [];
  const entries = src.entries;
  const findings: CloseFinding[] = pkg ? [...pkg.timing, ...pkg.needs_a_person] : report!.findings;
  const reconciled = [...entries.filter((e) => !isPrepaid(e)).map((e) => e.finding?.kind ?? e.source.split(":")[0]), ...findings.map((f) => f.kind)];
  const prepaid = entries.filter(isPrepaid).length;
  const preparer = pkg?.prepared_by ?? entries[0]?.prepared_by;

  const reviewer: string[] = [];
  if (pkg) {
    const tb = pkg.review.trial_balance_sums_to_zero;
    if (tb !== undefined) reviewer.push(tb ? "The trial balance sums to zero after the drafts." : "The trial balance does not sum to zero after the drafts.");
    reviewer.push(pkg.review.remaining_variances.length ? `${plural(pkg.review.remaining_variances.length, "variance is", "variances are")} still unexplained.` : "No variance is left unexplained.");
    const look = pkg.review.worth_a_look;
    if (look?.scorer) reviewer.push(`Ranked ${plural(look.items.length, "line", "lines")} worth a look with ${look.scorer.name} ${look.scorer.version}.`);
    else if (look?.note) reviewer.push(`No ranking: ${look.note}`);
    if (pkg.review.year_end) reviewer.push(`Year-end closing entry: ${pkg.review.year_end.closing_entry}.`);
  } else reviewer.push(report!.trial_balance_sums_to_zero ? "The trial balance sums to zero after posting." : "The trial balance does not sum to zero after posting.");

  let controller: string;
  if (pkg) controller = `Waiting for an approver other than ${preparer ?? "the preparer"}. Nothing posts before the decision.`;
  else {
    const r = report!;
    const ok = r.posted.filter((p) => p.ok).length;
    const refused = r.posted.length - ok;
    const notApproved = r.entries.filter((e) => !r.posted.some((p) => p.id === e.id)).length;
    controller = `Decided: ${ok} posted, ${refused} refused by the ledger, ${notApproved} not approved. Status: ${words(r.status)}.`;
  }

  return [
    { agent: "Reconciler", kind: "code", did: [reconciled.length ? `Matched the books to the bank statement and payables: ${plural(reconciled.length, "exception", "exceptions")} (${kinds(reconciled)}).` : "Matched the books to the bank statement and payables: no exceptions."] },
    { agent: "Analyst", kind: "model", did: [prepaid ? `Proposed ${plural(prepaid, "prepaid reclassification", "prepaid reclassifications")}.` : "Proposed no prepaid reclassification.", explained(src.commentary)] },
    { agent: "Preparer", kind: "code", did: [entries.length ? `Drafted ${plural(entries.length, "journal entry", "journal entries")}${preparer ? ` as ${preparer}` : ""}.` : "Drafted no journal entries."] },
    { agent: "Reviewer", kind: "code", did: reviewer },
    { agent: "Controller", kind: "person", did: [controller] },
  ];
}
