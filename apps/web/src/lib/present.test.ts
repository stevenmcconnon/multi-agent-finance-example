import assert from "node:assert/strict";
import { test } from "node:test";
import { PROGRESS_STEPS, SESSION_EXPIRED, THREAD_OWNER, answerOutcome, errorSentence, filingTitle, humanize, messageFields, middle, modelName, modelsLabel, nextStep, plainFigures, plainSection, progressStep, readableDate, sectionLabel, splitCitations, trustLine } from "./present.ts";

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

// the strings the API sends today (filing_assistant/evidence.py, agents/fact_selection.py)
const FACT = "AAPL net income for the fiscal year ended 2026-09-26: $132.18 billion (USD 132,175,000,000; XBRL concept NetIncomeLoss). [1]";
const CHANGE = "Change in AAPL net income from the fiscal year ended 2025-09-27 to 2026-09-26: +$20.16 billion (+18.0%), computed by the calculator tool. [3]";

test("the product view drops only the exact XBRL bracket and the tool name, keeping figures and markers", () => {
  assert.equal(plainFigures(FACT), "AAPL net income for the fiscal year ended 2026-09-26: $132.18 billion. [1]");
  assert.equal(plainFigures(CHANGE), "Change in AAPL net income from the fiscal year ended 2025-09-27 to 2026-09-26: +$20.16 billion (+18.0%). [3]");
  assert.equal(plainFigures("Loss: -$1.20 billion (USD -1,200,000,000; XBRL concept NetIncomeLoss)."), "Loss: -$1.20 billion.");
  assert.equal(plainFigures("EPS $6.08 (USD/shares 6.08; XBRL concept EarningsPerShareDiluted)."), "EPS $6.08.");
  assert.equal(plainFigures("15,000 shares (XBRL concept SharesOutstanding)."), "15,000 shares.");
  // anything else in brackets is the writer's own words and stays
  for (const keep of ["Revenue rose (see note 4).", "It grew (+18.0%) in fiscal 2026.", "(USD 5; concept X)", "Apple (XBRL concept) reported."]) assert.equal(plainFigures(keep), keep);
});

test("a citation section names a reported figure or a calculation, never a concept or a tool", () => {
  assert.equal(plainSection("XBRL fact RevenueFromContractWithCustomerExcludingAssessedTax, period ended 2026-09-26", 1), "Reported figure, period ended Sep 26, 2026");
  assert.equal(plainSection("XBRL fact Assets, as of 2026-09-26", 2), "Reported figure, as of Sep 26, 2026");
  assert.equal(plainSection("Calculator: derived from the two facts above", 3), "Calculated from sources 1 and 2");
  assert.equal(plainSection("Calculator: derived from the two facts above", 5), "Calculated from sources 3 and 4");
  assert.equal(plainSection("Calculator: derived from the two facts above", 1), "Calculated from the two figures above");
  assert.equal(plainSection("Item 1A. Risk Factors", 4), "Item 1A. Risk Factors");
  assert.equal(plainSection("preamble", 1), "");
  assert.equal(plainSection(null, 1), "");
});

test("engineering values read as words, with long ids cut in the middle", () => {
  assert.equal(humanize("awaiting_approval"), "Awaiting approval");
  assert.equal(humanize("closed"), "Closed");
  assert.equal(middle("0b975f62-135c-4711-bf25-2a9844391366"), "0b975f62…44391366");
  assert.equal(middle("short-id"), "short-id");
  assert.equal(middle("12345678901234567"), "12345678901234567"); // 17 characters: cutting saves nothing
});

test("a step message splits into named fields with list values and leftover prose", () => {
  assert.deepEqual(messageFields("intent=compare entities=['AAPL']"), { fields: [["intent", ["compare"]], ["entities", ["AAPL"]]], rest: "" });
  assert.deepEqual(messageFields("ran=['facts_sql', 'calculator', 'calculator']; facts answered it, document search skipped"), {
    fields: [["ran", ["facts_sql", "calculator", "calculator"]]],
    rest: "facts answered it, document search skipped",
  });
  assert.deepEqual(messageFields("grounded=True confidence=0.9"), { fields: [["grounded", ["True"]], ["confidence", ["0.9"]]], rest: "" });
  assert.deepEqual(messageFields("entities=[]"), { fields: [["entities", []]], rest: "" });
  assert.deepEqual(messageFields("plain words only"), { fields: [], rest: "plain words only" });
});
