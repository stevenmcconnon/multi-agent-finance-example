// Zod mirrors of services/finance_agents/contracts.py and docs/CONTRACTS.md. Nobody redefines these.
import { z } from "zod";

export const Principal = z.object({
  user_id: z.string(),
  org_id: z.guid(),
  org_slug: z.string(),
  groups: z.array(z.string()).default([]),
  roles: z.array(z.string()).default([]),
  token_issued_at: z.string().nullable().optional(),
});
export type Principal = z.infer<typeof Principal>;

export const PolicyDecision = z.object({
  allow: z.boolean(),
  action: z.string(),
  resource: z.string(),
  reasons: z.array(z.string()).default([]),
  policy_ids: z.array(z.string()).default([]),
  fail_closed: z.boolean().default(false),
});
export type PolicyDecision = z.infer<typeof PolicyDecision>;

export const Citation = z.object({
  document_id: z.guid(),
  chunk_id: z.guid().nullable().optional(),
  title: z.string().nullable().optional(),
  uri: z.string(),
  section: z.string().nullable().optional(),
  version: z.string().nullable().optional(),
  snippet: z.string().nullable().optional(),
});
export type Citation = z.infer<typeof Citation>;

export const Verification = z.object({
  grounded: z.boolean(),
  confidence: z.number().min(0).max(1),
  unsupported_claims: z.array(z.string()).default([]),
  verifier_model: z.string().default(""),
});

export const Answer = z.object({
  text: z.string(),
  citations: z.array(Citation),
  confidence: z.number().min(0).max(1),
  abstained: z.boolean().default(false),
  reason: z.string().nullable().optional(), // absent on an API older than the 2026-11-11 contract
  verification: Verification.nullable().optional(),
  thread_id: z.string(),
  trace_id: z.string().nullable().optional(),
});
export type Answer = z.infer<typeof Answer>;

const RetrievalChunk = z.object({
  document_id: z.guid(),
  title: z.string().nullable().optional(),
  section: z.string().nullable().optional(),
  score: z.number().nullable().optional(),
});

export const TurnEvent = z.discriminatedUnion("type", [
  z.object({
    type: z.literal("guardrail"),
    data: z.object({
      stage: z.enum(["input", "output"]),
      injection_suspected: z.boolean().optional(),
      redactions: z.array(z.string()).default([]),
      uncited: z.boolean().optional(),
    }),
  }),
  z.object({ type: z.literal("status"), data: z.object({ node: z.string(), message: z.string().default(""), agent: z.string().optional(), kind: z.enum(["deterministic", "model", "human"]).optional() }) }),
  z.object({ type: z.literal("policy"), data: PolicyDecision }),
  z.object({
    type: z.literal("retrieval"),
    data: z.object({ candidate_count: z.number().int(), chunks: z.array(RetrievalChunk) }),
  }),
  z.object({
    type: z.literal("tool"),
    data: z.object({
      tool: z.string(),
      ok: z.boolean(),
      latency_ms: z.number(),
      from_cache: z.boolean().default(false),
      error: z.string().nullable().optional(),
    }),
  }),
  z.object({ type: z.literal("token"), data: z.object({ text: z.string() }) }),
  z.object({
    type: z.literal("hitl"),
    data: z.object({ tool: z.string(), arguments: z.record(z.string(), z.unknown()), reason: z.string().default("") }),
  }),
  z.object({ type: z.literal("answer"), data: Answer }),
  z.object({ type: z.literal("error"), data: z.object({ code: z.string(), message: z.string() }) }),
]);
export type TurnEvent = z.infer<typeof TurnEvent>;

export const Checkpoint = z.object({
  checkpoint_id: z.string(),
  step: z.number().int(),
  node: z.string(),
  state_summary: z.unknown(),
  at: z.string(),
});
export type Checkpoint = z.infer<typeof Checkpoint>;

export const Document = z.object({
  id: z.guid(),
  title: z.string(),
  uri: z.string(),
  version: z.string().nullable().optional(),
  metadata: z.record(z.string(), z.unknown()).default({}),
});
export type Document = z.infer<typeof Document>;

// GET /config: which model backend is running, so the offline stub is never mistaken for a language model.
export const Config = z.object({ model_backend: z.string(), models: z.record(z.string(), z.string()).default({}) });
export type Config = z.infer<typeof Config>;

export const TokenResponse = z.object({ token: z.string() });

// Month-end close (docs/CLOSE.md, services/finance_agents/close/graph.py). Unknown fields are tolerated; the ones the
// screen reads are required.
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

// GET /close/periods: the entities and months the API can close, and the range of months it can generate. null = cannot generate.
export const PeriodMenu = z.object({
  entities: z.array(
    z.object({ entity: z.string(), periods: z.array(z.object({ period: z.string(), label: z.string(), source: z.string(), note: z.string().default("") })) }),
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
