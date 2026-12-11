// Zod mirrors of the month-end close contracts (docs/CLOSE.md, services/finance_agents/close/graph.py). Unknown fields are tolerated; the ones the
// screen reads are required.
import { z } from "zod";
import { Citation } from "./filing.ts";

const Cents = z.number().int();
export const JournalLine = z.object({ account: z.string(), debit_cents: Cents, credit_cents: Cents });
export type JournalLine = z.infer<typeof JournalLine>;

// A model's ranking of where to look first (close/anomaly/). It is a suggestion: nothing reads it to decide.
export const Attention = z.object({ score: z.number(), percentile: z.number().int(), reasons: z.array(z.string()) });
export type Attention = z.infer<typeof Attention>;

export const Balance = z.object({ account: z.string(), name: z.string(), before_cents: Cents, after_cents: Cents });
export type Balance = z.infer<typeof Balance>;

// What the close remembers from earlier periods (close/memory/). It informs a controller and decides nothing; it is
// untrusted text (a controller's note), so the screen only ever renders it as a quotation.
export const EarlierForEntry = z.object({
  rejected_before: z
    .array(
      z.object({
        period: z.string(),
        decided_by: z.string(),
        decided_on: z.string(),
        note: z.string(),
        remembered_as: z.string(), // "a note" | "a note, not a rule"
        same_vendor: z.boolean().optional(),
        same_amount_band: z.boolean().optional(),
      }),
    )
    .default([]),
  approved_before: z.object({ times: z.number().int(), label: z.string() }).optional(),
});
export type EarlierForEntry = z.infer<typeof EarlierForEntry>;

export const EarlierExplanation = z.object({ period: z.string(), name: z.string().optional(), decided_by: z.string(), decided_on: z.string(), text: z.string() });

// The agent version and rollout cohort a run was assigned (close/versions.py), kept for the whole run.
export const Release = z.object({ version: z.string(), cohort: z.string(), reason: z.string().default(""), bucket: z.number().int().optional() });
export type Release = z.infer<typeof Release>;

export const CloseEntry = z.object({
  id: z.string(),
  memo: z.string(),
  source: z.string(), // the id of the finding it came from
  lines: z.array(JournalLine),
  status: z.string(),
  prepared_by: z.string(),
  why: z.string().default(""),
  // The finding it came from, with its guarded evidence, and the server's running balance of each touched account.
  finding: z.object({ id: z.string(), kind: z.string(), evidence: z.record(z.string(), z.unknown()).default({}) }).optional(),
  balances: z.array(Balance).default([]),
  from_earlier_closes: EarlierForEntry.optional(),
  rejection_note: z.string().optional(), // on a final report, only for an entry the approver rejected (redacted by the server)
});
export type CloseEntry = z.infer<typeof CloseEntry>;

export const CloseFinding = z.object({
  id: z.string(),
  kind: z.string(),
  treatment: z.enum(["entry", "timing", "human", "explain"]),
  level: z.enum(["info", "confirm", "blocker"]),
  amount_cents: Cents,
  summary: z.string(),
  evidence: z.record(z.string(), z.unknown()).default({}),
  flags: z.array(z.string()).default([]),
  attention: Attention.optional(),
});
export type CloseFinding = z.infer<typeof CloseFinding>;

export const Commentary = z.object({
  account: z.string(),
  text: z.string(),
  citations: z.array(Citation).default([]),
  grounded: z.boolean(),
  verifier_model: z.string().default(""),
  attention: Attention.optional(),
  from_earlier_closes: z.array(EarlierExplanation).default([]),
});
export type Commentary = z.infer<typeof Commentary>;

export const Variance = z.object({
  account: z.string(),
  name: z.string(),
  current_cents: Cents,
  prior_cents: Cents,
  change_cents: Cents,
  change_pct: z.number().nullable().optional(),
});
export type Variance = z.infer<typeof Variance>;

export const WorthALook = z.object({
  label: z.string(),
  scorer: z
    .object({ name: z.string(), version: z.string(), history_lines: z.number().int(), history_hash: z.string(), history_source: z.string() })
    .nullable(),
  note: z.string().default(""), // why there is no score, when there is none
  items: z.array(z.object({ account: z.string(), date: z.string(), amount_cents: Cents, attention: Attention })),
});
export type WorthALook = z.infer<typeof WorthALook>;

// Where the books came from. A kind this app does not know is dropped rather than failing the whole close screen.
export const BooksSource = z.object({ kind: z.enum(["demo", "generated"]), seed: z.string().nullable().default(null), note: z.string().default("") });
export type BooksSource = z.infer<typeof BooksSource>;

// A month's latest close, as the periods list reports it. Absent on an older API; an unknown state is dropped, not fatal.
export const PeriodState = z.enum(["not_started", "awaiting_approval", "open", "closed"]);
export type PeriodState = z.infer<typeof PeriodState>;

// GET /close/periods: the entities and months the API can close, and the range of months it can generate. null = cannot generate.
// Each month may carry its latest close (state, thread_id, who prepared and decided it); a generated month has source "generated".
export const PeriodMenu = z.object({
  entities: z.array(
    z.object({
      entity: z.string(),
      name: z.string().optional(), // display name
      periods: z.array(
        z.object({
          period: z.string(),
          label: z.string(),
          source: z.string(),
          note: z.string().default(""),
          state: PeriodState.optional().catch(undefined),
          thread_id: z.string().nullable().optional(),
          prepared_by: z.string().nullable().optional(),
          decided_by: z.string().nullable().optional(),
        }),
      ),
    }),
  ),
  generate: z.object({ from: z.string(), to: z.string() }).nullable().default(null),
});
export type PeriodMenu = z.infer<typeof PeriodMenu>;

export const ClosePackage = z.object({
  books_source: BooksSource.optional().catch(undefined),
  agent_version: z.string().optional(),
  release: Release.nullable().optional(),
  entity: z.string(),
  period: z.string(),
  prepared_by: z.string(),
  entries: z.array(CloseEntry),
  // Entries posted in an earlier run of a year-end close: shown read-only, never decided. Absent = none.
  posted_earlier: z.array(CloseEntry).default([]),
  timing: z.array(CloseFinding),
  needs_a_person: z.array(CloseFinding),
  commentary: z.array(Commentary),
  accounts: z.record(z.string(), z.string()).default({}), // account number -> name, from the chart
  trial_balance: z.object({ before: z.record(z.string(), Cents), after: z.record(z.string(), Cents) }).default({ before: {}, after: {} }),
  review: z
    .object({
      trial_balance_sums_to_zero: z.boolean().optional(),
      remaining_variances: z.array(Variance).default([]),
      worth_a_look: WorthALook.optional(),
      // At a fiscal year-end: whether the closing entry was proposed, held until the adjusting entries post, or not needed.
      year_end: z.object({ closing_entry: z.string(), why: z.string().default("") }).optional(),
    })
    .default({ remaining_variances: [] }),
});
export type ClosePackage = z.infer<typeof ClosePackage>;

export const CloseReport = z.object({
  books_source: BooksSource.optional().catch(undefined),
  status: z.string(),
  reason: z.string().default(""),
  entity: z.string(),
  period: z.string(),
  findings: z.array(CloseFinding),
  carried_forward: z.array(z.string()).default([]),
  commentary: z.array(Commentary).default([]),
  entries: z.array(CloseEntry),
  posted_earlier: z.array(CloseEntry).default([]), // always present on a final report; shown read-only
  decided_by: z.string().nullable().optional(), // who decided the package; absent on an older API
  posted: z.array(z.object({ id: z.string(), ok: z.boolean(), error: z.string().nullable().optional() })),
  accounts: z.record(z.string(), z.string()).default({}),
  unadjusted_trial_balance: z.record(z.string(), Cents).default({}),
  adjusted_trial_balance: z.record(z.string(), Cents).default({}),
  agent_version: z.string().optional(),
  release: Release.nullable().optional(),
  trial_balance_sums_to_zero: z.boolean().default(false),
  errors: z.array(z.string()).default([]),
  trace_id: z.string().nullable().optional(),
});
export type CloseReport = z.infer<typeof CloseReport>;

export const CloseOutcome = z.object({
  status: z.string(), // awaiting_approval | closed | open | blocked | failed
  thread_id: z.string(),
  package: ClosePackage.optional(),
  report: CloseReport.optional(),
  trace_id: z.string().nullable().optional(),
});
export type CloseOutcome = z.infer<typeof CloseOutcome>;
