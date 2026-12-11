import assert from "node:assert/strict";
import { test } from "node:test";
import { PROGRESS_STEPS, SESSION_EXPIRED, THREAD_OWNER, answerOutcome, errorSentence, filingTitle, modelName, modelsLabel, nextStep, progressStep, readableDate, sectionLabel, splitCitations, trustLine } from "./present.ts";

test("model ids read as names, the stub never as 'fake'", () => {
  assert.equal(modelName("fake"), "offline stub");
  assert.equal(modelName("offline-stub"), "offline stub");
  assert.equal(modelName("us.anthropic.claude-sonnet-5-5"), "Claude Sonnet 5.5");
  assert.equal(modelName("us.anthropic.claude-haiku-5-5"), "Claude Haiku 5.5");
  assert.equal(modelName("amazon.titan-embed-text-v2:0"), "amazon.titan-embed-text-v2:0");
});

test("the preamble placeholder is not a section name", () => {
  assert.equal(sectionLabel("preamble"), "");
  assert.equal(sectionLabel(null), "");
  assert.equal(sectionLabel("Item 1A. Risk Factors"), "Item 1A. Risk Factors");
});

test("API errors become one sentence, never raw JSON", () => {
  assert.equal(errorSentence(403, '{"detail":"thread 123 belongs to another principal"}'), THREAD_OWNER);
  assert.equal(errorSentence(403, '{"detail":"nope"}'), "This identity is not permitted to do that.");
  assert.equal(errorSentence(401, '{"detail":"invalid token: Not enough segments"}'), SESSION_EXPIRED);
  assert.equal(errorSentence(429, '{"detail":"rate limit exceeded"}'), "Too many questions in a minute. Wait a moment and try again.");
  assert.equal(
    errorSentence(422, '{"detail":{"reasons":["too_long","something_new"]}}'),
    "The question was not accepted: it is too long; something new.",
  );
  assert.equal(
    errorSentence(422, '{"detail":[{"type":"string_too_short","msg":"String should have at least 1 character"}]}'),
    "The question was not accepted: String should have at least 1 character.",
  );
  assert.equal(errorSentence(500, "Internal Server Error"), "The API answered 500: Internal Server Error");
  assert.equal(errorSentence(502, ""), "The API answered 502.");
  for (const s of [errorSentence(422, '{"detail":{"x":1}}'), errorSentence(500, '{"detail":{"x":1}}')]) assert.ok(!s.includes("{"), s);
});

test("the headline follows Answer.reason and falls back to abstained when it is absent", () => {
  assert.equal(answerOutcome("answered", false).kind, "answer");
  assert.equal(answerOutcome(undefined, false).kind, "answer");
  assert.deepEqual(answerOutcome(undefined, true), { kind: "none", badge: "No answer", headline: "" });
  assert.equal(answerOutcome("no_relevant_evidence", true).headline, "None of the documents this person may read answer the question");
  assert.equal(answerOutcome("action_done", false).kind, "done");
  assert.equal(answerOutcome("action_forbidden", true).headline, "Not permitted for this role");
  assert.equal(answerOutcome("some_future_reason", true).badge, "No answer");
});


test("a refused close decision shows plain words, not the body", () => {
  const body = (code: string) => JSON.stringify({ detail: { code, message: "raw server message" } });
  assert.match(errorSentence(403, body("preparer_cannot_decide")), /prepared this close/);
  assert.match(errorSentence(403, body("not_permitted_to_decide")), /role is not permitted/);
  assert.match(errorSentence(422, body("invalid_decision")), /did not accept/);
  assert.equal(errorSentence(422, body("brand_new_code")), "raw server message");
  assert.ok(!errorSentence(403, body("preparer_cannot_decide")).includes("{"));
});

test("citation markers become numbers only when that source exists", () => {
  assert.deepEqual(splitCitations("Revenue was $1 [1].", 1), ["Revenue was $1 ", 1, "."]);
  assert.deepEqual(splitCitations("[1][2] and [3]", 2), [1, 2, " and [3]"]);
  assert.deepEqual(splitCitations("no markers", 0), ["no markers"]);
  assert.deepEqual(splitCitations("[0] stays", 3), ["[0] stays"]);
});

test("a filing title splits into its name and a readable date", () => {
  assert.deepEqual(filingTitle("AAPL 10-K filed 2026-11-03"), { name: "AAPL 10-K", filed: "Nov 3, 2026" });
  assert.deepEqual(filingTitle("FIN-POL-009 Journal entry approval"), { name: "FIN-POL-009 Journal entry approval", filed: "" });
  assert.equal(readableDate("2026-11-03T00:00:00Z"), "Nov 3, 2026");
  assert.equal(readableDate("soon"), "");
});

test("the trust line says how many sources and how sure, in words", () => {
  assert.deepEqual(trustLine(1, 0.97, true), { tone: "good", text: "Checked against 1 source · high confidence" });
  assert.deepEqual(trustLine(2, 0.6, undefined), { tone: "warn", text: "Checked against 2 sources · medium confidence" });
  assert.equal(trustLine(0, 0.9, true).tone, "warn");
  assert.equal(trustLine(1, 0.9, false).tone, "bad");
});

test("every non-answer reason says what to try next", () => {
  assert.match(nextStep("action_forbidden"), /operations admin/);
  assert.match(nextStep(undefined), /rephras/);
});

test("the progress step follows the furthest stage reached and never goes back", () => {
  assert.equal(progressStep([]), 0);
  assert.equal(progressStep([{ type: "guardrail", data: { stage: "input" } }, { type: "status", data: { node: "understand", agent: "Planner" } }]), 0);
  assert.equal(progressStep([{ type: "policy", data: {} }]), 1);
  assert.equal(progressStep([{ type: "policy", data: {} }, { type: "tool", data: {} }, { type: "status", data: { node: "plan" } }]), 2);
  assert.equal(progressStep([{ type: "token", data: { text: "x" } }]), 3);
  assert.equal(progressStep([{ type: "guardrail", data: { stage: "output" } }]), PROGRESS_STEPS.length - 1);
});

test("every backend but the stub names real models", () => {
  assert.deepEqual(modelsLabel("fake", { generate: "offline-stub" }), { live: false, text: "offline stub" });
  assert.deepEqual(modelsLabel("anthropic", { generate: "claude-sonnet-5-5", verify: "claude-haiku-5-5" }), { live: true, text: "Claude Sonnet 5.5 · Claude Haiku 5.5" });
  assert.deepEqual(modelsLabel("bedrock", {}), { live: true, text: "bedrock" });
});
