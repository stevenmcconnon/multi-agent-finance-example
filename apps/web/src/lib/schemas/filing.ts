// Zod mirrors of the question-and-answer contracts over filings: citations, answers, streamed turn events, documents. Nothing about the close.
import { z } from "zod";
import { PolicyDecision } from "./system.ts";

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

export const Document = z.object({
  id: z.guid(),
  title: z.string(),
  uri: z.string(),
  version: z.string().nullable().optional(),
  metadata: z.record(z.string(), z.unknown()).default({}),
});
export type Document = z.infer<typeof Document>;

