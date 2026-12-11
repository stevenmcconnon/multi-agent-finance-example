# Architecture decision record (ADR) 0015: close memory informs the controller and never decides

Status: accepted · 2026-12

## Context

A controller closes the same entity every month and decides the same kinds of entries again: the monthly bank fee, an
invoice from a regular vendor, a software variance that has the same reason each year. Today every close starts from
nothing, so the controller re-reads a rejection note they wrote last month and the Analyst re-explains a variance as if
it had never been explained. The two rules in [CLOSE.md](../CLOSE.md) still bind: the model never originates a number (it may repeat figures that code computed as evidence; code withholds an explanation with a figure, sign or
rise or fall the evidence lacks, and a verifier model checks what code does not, as CLOSE.md states), and a
second person approves before anything posts. Memory must help with the first problem without touching either rule.

## Decision

The close keeps a small, keyed, organization-scoped memory of what controllers decided, and shows it as evidence and
labels. It never changes which entries are proposed, their amounts, a finding's treatment or level, or whether approval is
required (`close/memory/`, `close/feedback.py` `record_decision`).

- **What is remembered**, per organization and entity, never across organizations: a rejection with the controller's note
  (redacted) and the entry's pattern (kind, accounts, vendor or memo words, amount band); each entry approved and posted,
  under the same pattern; and a grounded variance explanation from a package the controller approved in full, with its
  figures masked. A rejection note that reads like a standing instruction ("never", "always", "going forward") is stored
  as a note and labelled "a note, not a rule": a note may be a mistake, and a person promotes rules, as a rejection becomes
  an evaluation case only when a person promotes it ([CLOSE.md](../CLOSE.md) section 8).
- **Written only from a controller's decision.** The writer takes the approver principal and refuses the preparer and
  anyone without the role that Cedar lets post (`write_tools_admin`). No tool exposes memory to a model, and the close agents (`close/agents/`)
  only call the read functions. Every row carries who decided, when, the thread id and `CLOSE_AGENT_VERSION`.
- **Read by key, deterministically.** Organization, entity, namespace, then a key prefix (kind, vendor words, accounts),
  from strictly earlier periods only, so a close never cites itself and a re-run of a month is unchanged. The package shows
  "From earlier closes" (`from_earlier_closes`) beside the entry or the variance: dates, who decided, the note, and
  "approved 3 times before". The Preparer attaches it to the entry and the Analyst to the commentary; both fields are
  absent when memory is empty, so a first close is byte-identical to one with no memory feature.
- **A remembered sentence is evidence text, held to the same gate.** The Analyst drafts first from this period's evidence
  alone; that draft alone decides whether the variance is explained or goes to a person. Only when it stands is a second
  draft made with the remembered quote added, and used only if it also passes the number gate (checked against this
  period's evidence alone: the quote is not gate evidence, so an old "rose" cannot pass a new one) and the verifier.
  Figures in a remembered explanation are masked when stored ("[earlier figure]") and the evidence line names the month
  in words, so the quote adds no figure, and the eval invariant (every dollar figure in the model's text appears in this
  period's computed findings) holds.
- **Untrusted text, twice.** A note is redacted and withheld whole if it reads as an instruction to a model (the close's
  input guardrail) before it is stored, and again when it is recalled, because a row may come from another writer.
- **Bounded, erasable, fail-soft.** The newest six rows under one pattern are kept: old decisions fade, a vendor is
  replaced, and a key cannot grow without bound; "approved N times" reads "6 or more" at the cap. `list_memory` and
  `forget` work per organization for an administrator, and erasure writes an audit row. A row that fails validation is
  skipped with a warning, and a store that fails to answer yields an empty memory; neither stops a close.
- **A port with two adapters.** `MemoryStore` has an in-memory adapter (default) and a Postgres adapter over the table
  `close_memory` (`db/migrations/0003_close_memory.sql`), keyed by organization, entity, namespace and key. Every statement
  filters on `org_id`, and a test pins that.

In production: the Postgres adapter, with recall keyed as above, and an embedding index only if vendors are spelled many
    ways across thousands of rows.
In this demo: the in-memory adapter unless `HR_CLOSE_MEMORY=postgres`, because the close must run with the database down;
    memory then lasts for one process, and the Postgres adapter was exercised against a recording stand-in, not a server.

## Alternatives

- **Stuffing conversation history into the prompt.** Unbounded, not keyed by organization and entity, mixes a controller's
  free text into every prompt, and gives no way to show a controller where a sentence came from or to delete it.
- **Vector (embedding) memory.** Fuzzy recall cannot be pinned by a test, can return another vendor's decision, and needs an
  embedding model call per entry. At a few dozen decisions a month a keyed lookup is enough; revisit when it is not.
- **Letting memory approve after N confirmations.** An entry approved three times could be approved a fourth time without a
  person. That moves money on a count, and a wrong early approval would repeat quietly; a pattern can also change under a
  stable name (the same vendor, a different amount). The count is a label; approval stays one person's decision each time.
- **Promoting a remembered note to a rule automatically.** Same reason as feedback to evaluations: the note may be a mistake.

## Consequences

- A controller sees last month's rejection and its reason next to a similar entry, and "approved before" next to a regular
  one, without the software deciding anything differently.
- A remembered explanation costs one more model call and verifier check per variance that has one. Not measured.
- With the offline stub the quote is concatenated into the explanation as evidence text, which reads awkwardly; a real model
  would weave it in. Never run against a real model here.
- A reject-then-approve of a different entry under the same pattern shows both labels; the controller reads them.
- An explanation counts as accepted when the package was approved in full and everything posted; the controller is not
  asked about each explanation, so "accepted" means "not rejected in a closed package". The screen could ask.
- A decision reached by a controller who was misled by an earlier label is remembered too. Erasure is the repair.

## What is simulated

No real controller has decided anything here: the two-period demonstration is built from the evaluation books, with
amounts differing by month. Postgres behaviour (the upsert, the `starts_with` prefix read, the cascade on the organization)
was not run against a server. No cost, latency or recall-quality figure was measured.
