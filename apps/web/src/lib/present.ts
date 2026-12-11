// Pure wording helpers: what a person reads instead of a model id, an HTTP body or a reason code. No deps, so node --test runs them.
import { refusalText } from "./close.ts";

export function modelName(id: string): string {
  if (id === "fake" || id === "offline-stub") return "offline stub";
  if (id.includes("claude-sonnet-5-5")) return "Claude Sonnet 5.5";
  if (id.includes("claude-haiku-5-5")) return "Claude Haiku 5.5";
  return id;
}

/** "" for the placeholder the ingest pipeline gives text before the first heading. */
export const sectionLabel = (section?: string | null) => (!section || section.trim().toLowerCase() === "preamble" ? "" : section);

// The Researcher's structured lines (filing_assistant/evidence.py `fact_line` and its citation section, and
// agents/fact_selection.py `change_line`) carry the exact value, the XBRL (eXtensible Business Reporting Language)
// concept and the tool name for engineers. The product view reads them without that; the engineering view shows them whole.
const FACT_NOTE = / \((?:USD(?:\/shares)? -?[\d,]+(?:\.\d+)?; )?XBRL concept \w+\)/g;
const CALCULATOR_NOTE = /, computed by the calculator tool(?=\.)/g;
/** "$478.83 billion (USD 478,834,000,000; XBRL concept Revenues)." -> "$478.83 billion.": only that exact bracket goes. */
export const plainFigures = (text: string) => text.replace(FACT_NOTE, "").replace(CALCULATOR_NOTE, "");

/** A citation's section in plain words: a reported XBRL fact and the calculator's line name no concept or tool. `n` is the citation's number. */
export function plainSection(section: string | null | undefined, n: number): string {
  const s = sectionLabel(section);
  const fact = /^XBRL fact \w+, (period ended|as of) (\d{4}-\d{2}-\d{2})$/.exec(s);
  if (fact) return `Reported figure, ${fact[1]} ${readableDate(fact[2])}`;
  // the calculator's line always follows the two facts it was computed from (filing_assistant/agents/researcher.py)
  if (s === "Calculator: derived from the two facts above") return n > 2 ? `Calculated from sources ${n - 2} and ${n - 1}` : "Calculated from the two figures above";
  return s;
}

/** "awaiting_approval" -> "Awaiting approval": a code value in words; the raw value stays beside it in small print. */
export const humanize = (code: string) => {
  const s = code.replaceAll("_", " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
};

/** A long identifier cut in the middle so both ends stay recognisable: "0b975f62…a9844391366" style. Short ones stay whole. */
export const middle = (id: string, keep = 8) => (id.length <= keep * 2 + 1 ? id : `${id.slice(0, keep)}…${id.slice(-keep)}`);

/** A step message such as "intent=compare entities=['AAPL']; facts answered it" as named fields with list values, plus the prose left over. */
export function messageFields(message: string): { fields: [string, string[]][]; rest: string } {
  const fields: [string, string[]][] = [];
  const rest = message.replace(/(\w+)=(\[[^\]]*\]|[^\s;,]+)/g, (_, key: string, raw: string) => {
    const values = raw.startsWith("[") ? raw.slice(1, -1).split(",").map((v) => v.trim().replace(/^['"]|['"]$/g, "")).filter(Boolean) : [raw];
    fields.push([key, values]);
    return "";
  });
  return { fields, rest: rest.replace(/^[\s;,]+|[\s;,]+$/g, "").replace(/\s{2,}/g, " ") };
}

export const SESSION_EXPIRED = "Your session expired. Pick a persona to continue.";
export const STREAM_CLOSED = "The connection closed before the turn finished. Ask again.";
export const THREAD_OWNER = "This thread belongs to someone else, because a thread belongs to the person who opened it. Start a new thread to continue.";

const GUARDRAIL_REASON: Record<string, string> = {
  too_long: "it is too long",
  control_characters: "it contains control characters",
  empty_after_redaction: "nothing is left of it once personal data is removed",
  bedrock_guardrail: "the content filter blocked it",
};

/** One short sentence for a failed API call; never the raw JSON body. */
export function errorSentence(status: number, body: string): string {
  let detail: unknown = body;
  try {
    detail = (JSON.parse(body) as { detail?: unknown }).detail ?? "";
  } catch {
    // not JSON: keep the text
  }
  if (status === 401) return SESSION_EXPIRED;
  // a refused decision: {"detail": {"code": "...", "message": "..."}}
  const coded = detail as { code?: unknown; message?: unknown } | null;
  if ((status === 403 || status === 422) && typeof coded?.code === "string") {
    const words = refusalText(coded.code);
    return words !== coded.code ? words : typeof coded.message === "string" && coded.message ? coded.message : `The API refused it (${coded.code.replaceAll("_", " ")}).`;
  }
  if (status === 403) return typeof detail === "string" && detail.includes("thread") ? THREAD_OWNER : "This identity is not permitted to do that.";
  if (status === 429) return "Too many questions in a minute. Wait a moment and try again.";
  if (status === 422) {
    // the input guardrail sends {reasons: [...]}; FastAPI's own validation sends [{msg}]
    const raw = Array.isArray(detail) ? detail.map((d) => (d as { msg?: unknown }).msg) : ((detail as { reasons?: unknown } | null)?.reasons ?? []);
    const reasons = (Array.isArray(raw) ? raw : []).filter((r): r is string => typeof r === "string").map((r) => GUARDRAIL_REASON[r] ?? r.replaceAll("_", " "));
    return reasons.length ? `The question was not accepted: ${reasons.join("; ")}.` : "The question was not accepted.";
  }
  return typeof detail === "string" && detail ? `The API answered ${status}: ${detail.slice(0, 200)}` : `The API answered ${status}.`;
}

// kind: "answer" = the full answer card; "done" = a completed action (green); "none" = no answer (amber).
export type Outcome = { kind: "answer" | "done" | "none"; badge: string; headline: string };

const ANSWERED: Outcome = { kind: "answer", badge: "Answered", headline: "" };
const none = (headline: string, badge = "No answer"): Outcome => ({ kind: "none", badge, headline });
const BY_REASON: Record<string, Outcome> = {
  answered: ANSWERED,
  no_relevant_evidence: none("None of the documents this person may read answer the question"),
  out_of_scope: none("Not a question about the filings"),
  not_grounded: none("Withheld: the draft failed verification"),
  policy_denied: none("Not permitted"),
  model_declined: none("The model declined"),
  action_done: { kind: "done", badge: "Action completed", headline: "" },
  action_denied: none("Action not approved", "No action"),
  action_forbidden: none("Not permitted for this role", "No action"),
  action_failed: none("The action failed", "No action"),
};

/** Answer.reason is absent on an older API, so `abstained` decides then (and for a reason this build does not know). */
export function answerOutcome(reason: string | null | undefined, abstained: boolean): Outcome {
  return (reason ? BY_REASON[reason] : undefined) ?? (abstained ? none("") : ANSWERED);
}

/** The answer text split at its citation markers: "[2]" becomes the number 2 when a second source exists, else stays text. */
export function splitCitations(text: string, count: number): Array<string | number> {
  const parts: Array<string | number> = [];
  let last = 0;
  for (const m of text.matchAll(/\[(\d+)\]/g)) {
    const n = Number(m[1]);
    if (n < 1 || n > count) continue;
    if (m.index > last) parts.push(text.slice(last, m.index));
    parts.push(n);
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

/** "AAPL 10-K filed 2026-11-03" reads as a name and a date; a title with no filing date stays whole. */
export function filingTitle(title: string): { name: string; filed: string } {
  const m = /^(.*?)\s*filed (\d{4}-\d{2}-\d{2})\s*$/.exec(title);
  return m ? { name: m[1], filed: readableDate(m[2]) } : { name: title, filed: "" };
}

/** "2026-11-03" (or a full timestamp) as "Nov 3, 2026"; "" when it is not a date. */
export function readableDate(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m) return "";
  return new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])).toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" });
}

export type TrustTone = "good" | "warn" | "bad";
/** The plain-words line under an answer, instead of a meter and a verifier report. */
export function trustLine(sources: number, confidence: number, grounded: boolean | undefined): { tone: TrustTone; text: string } {
  const level = confidence >= 0.8 ? "high" : confidence >= 0.5 ? "medium" : "low";
  if (grounded === false) return { tone: "bad", text: "Some claims could not be matched to a source" };
  const checked = sources ? `Checked against ${sources} source${sources === 1 ? "" : "s"}` : "No sources cited";
  return { tone: !sources || level === "low" ? "warn" : level === "high" ? "good" : "warn", text: `${checked} · ${level} confidence` };
}

/** What a person can do after a non-answer, by Answer.reason. */
const NEXT_STEP: Record<string, string> = {
  no_relevant_evidence: "Try a question about a filing on your Documents list, or name the company and the year.",
  out_of_scope: "Ask about a company filing: a reported figure, a described risk or a board change.",
  not_grounded: "Try a narrower question, such as one figure for one year.",
  policy_denied: "Your role cannot read what this needs. Someone with access to these filings can ask it.",
  model_declined: "Rephrase the question and ask again.",
  action_denied: "Nothing was changed. Ask again if you want to request it once more.",
  action_forbidden: "Only an operations admin can request this action.",
  action_failed: "Nothing was changed. Try again in a moment.",
};
export const nextStep = (reason: string | null | undefined) => (reason && NEXT_STEP[reason]) || "Try rephrasing the question, or pick one of the examples.";

// The five plain-words steps a turn shows while it runs. The index only moves forward.
export const PROGRESS_STEPS = ["Checking the question", "Checking permissions", "Looking up the filings", "Writing the answer", "Checking the answer"] as const;
type StepEvent = { type: string; data?: unknown };
/** Which of PROGRESS_STEPS a turn has reached, from the events streamed so far. */
export function progressStep(events: StepEvent[]): number {
  let step = 0;
  for (const e of events) {
    const d = (e.data ?? {}) as { node?: string; agent?: string; stage?: string };
    const at =
      e.type === "policy" || d.agent === "Guard" ? 1
      : e.type === "retrieval" || e.type === "tool" || d.node === "act" || d.agent === "Researcher" ? 2
      : e.type === "token" || d.node === "generate" || d.agent === "Writer" ? 3
      : d.node === "verify" || d.agent === "Judge" || (e.type === "guardrail" && d.stage === "output") ? 4
      : 0;
    step = Math.max(step, at);
  }
  return step;
}

/** Any backend but the offline stand-in ("fake") calls real models; name the writing and the checking model. */
export function modelsLabel(backend: string, models: Record<string, string>): { live: boolean; text: string } {
  if (backend === "fake") return { live: false, text: "offline stub" };
  const names = [models.generate, models.verify].filter(Boolean).map((id) => modelName(id!));
  return { live: true, text: [...new Set(names)].join(" · ") || backend };
}

/** What each demo person does, in the words the home page and sign-in use (docs/CONTRACTS.md "Personas"). */
export const PERSONA_CAN = {
  alice: { does: "Prepares the close", reads: "Reads annual (10-K) and current (8-K) reports" },
  bob: { does: "Read only", reads: "Reads current reports (8-K) only" },
  carol: { does: "Approves the close and write actions", reads: "Reads no filings: separation of duties" },
} as const;

export const displayName = (userId: string) => userId.charAt(0).toUpperCase() + userId.slice(1);
