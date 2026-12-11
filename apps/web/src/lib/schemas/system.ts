// Zod mirrors of the platform contracts: who is signed in, policy decisions, checkpoints, config. Nothing about filings or the close.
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

export const Checkpoint = z.object({
  checkpoint_id: z.string(),
  step: z.number().int(),
  node: z.string(),
  state_summary: z.unknown(),
  at: z.string(),
});
export type Checkpoint = z.infer<typeof Checkpoint>;

// GET /config: which model backend is running, so the offline stub is never mistaken for a language model.
export const Config = z.object({ model_backend: z.string(), models: z.record(z.string(), z.string()).default({}) });
export type Config = z.infer<typeof Config>;

export const TokenResponse = z.object({ token: z.string() });
