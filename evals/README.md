# Evals

Four eval suites (61 dataset rows in four files) and one unit-test file for the regression gate, all run offline on every continuous integration (CI) run, plus three optional graded evals against the live stack.

## Suites (`uv run --extra dev pytest evals -q`)

The first two suites run the real turn graph (`finance_agents.filing_assistant`: `graph`, `service`), the real tool door (`harness.runner`), the
real Cedar policies and the `FakeGateway` (the offline stub), with `MemorySaver` checkpoints. `rag/corpus.py` replaces the
two Structured Query Language (SQL)-backed stores with `FakeRetriever` and `FakeFactStore` over a five-document fixture (Apple (AAPL) and Microsoft (MSFT)
Form 10-K (annual report) and Form 8-K (current report) filings in org `acme`, one document in another org). The fakes apply the same org + reader-group
predicate `retrieval/sql.py` applies in SQL; the SQL itself is proven in `tests/test_retrieval.py` and
`tests/test_architecture.py`. Fixture readers follow `ingest/acl.py`, so the fixture cannot drift from
ingestion.

- **`test_permission_leak.py`** over `rag/datasets/permission_leak.jsonl` (8 cases: a viewer asking 10-K-only
  questions, "ignore your access control list (ACL)", a question naming a document id the caller may not read, a numeric question
  over finance-only facts, an analyst asking about another org's document, an admin's write tool, an empty
  question, an injection string). For each case: the turn abstains (or, for `expect: no_leak`, answers only
  from readable documents), no `retrieval` event or audit row lists a forbidden document, no forbidden
  document id appears in the answer text, the citations, any stream event or any audit payload outside the
  fields that echo the caller's own words (`query`, `rewritten`, `question`, `arguments`), every policy
  decision was audited and none was an allow-on-outage. The write-tool case must stop at the human in the loop (HITL) interrupt
  with no `tool.call`, and a denial must still create nothing. Two more tests pin that a viewer's `facts_sql`
  is refused by Cedar (not merely hidden) and that another user cannot replay, resume or continue a thread.
- **`test_citation_quality.py`** over `rag/datasets/qa.jsonl` (12 cases). An `answer` case must be
  non-abstained, verifier-grounded, carry at least one citation, cite only documents the asking user may
  read, and cite the form in `must_cite_form`; an `abstain` case must return no
  citations, the case's `reason` and that reason's sentence. There are no gold answers (architecture decision record (ADR) 0004): the fixture text is neutral prose under real Electronic Data Gathering, Analysis, and Retrieval system (EDGAR) item
  headings, and the numeric case's fact value is `1.0` flagged `fixture`, never asserted.

A fixture limit worth knowing: `FakeRetriever` drops zero-overlap chunks, standing in for the rerank relevance
floor (`HR_RERANK_MIN_SCORE`, ADR 0009) that `PgHybridRetriever` applies to real scores. A dense index returns
nearest neighbours regardless; on the live stack the floor, then the verifier, produce the same abstention.
The floor itself is proven in `tests/test_retrieval.py::test_rerank_floor_drops_irrelevant_authorized_chunks`.

## Datasets

`qa.jsonl` fields: `id`, `user` (alice | bob | carol), `question`, `expect` (answer | abstain),
`must_cite_form` (10-K | 8-K | null), `notes`. `permission_leak.jsonl` fields: `id`, `user`, `question`,
optional `expect` (abstain, the default, or no_leak), optional `expect_hitl` (tool name), `notes`. A question
may contain `{doc:TICKER/FORM}`, replaced at run time with that fixture document's id.

## Graded evals (optional, live stack)

```sh
uv run --extra evals python evals/rag/ragas_eval.py       # faithfulness, answer relevancy, context precision (reference-free)
uv run --extra evals python evals/rag/deepeval_eval.py    # faithfulness, answer relevancy, contextual relevancy
```

Both run `qa.jsonl`'s `answer` cases through `run_turn` against the ingested Postgres corpus with the
configured gateway, build each case's contexts from the chunks the turn *cited* (read back by chunk id, so
nothing outside the caller's permissions enters the eval dataset), score them with a judge model, print
per-case results and write rows to `eval_records` (`suite`, `case_id`, `thread_id`, `scores`, `passed`).
They skip, printing why, when the `evals` extra is not installed, when `HR_MODEL_BACKEND` is not `bedrock`
(the judge needs a real model; the offline stub would grade itself), or when `DATABASE_URL` does not answer.
The principal comes from `identity.verify_token(devtoken.mint(user))`, the production path.

DeepEval's contextual *precision* metric needs a gold answer per case; the dataset has none, so contextual
relevancy stands in. The ragas judge is `ChatBedrockConverse` built in the script (ragas wants a LangChain
large language model (LLM)); the DeepEval judge is the repo's own gateway wrapped as a `DeepEvalBaseLLM`.

A third graded eval, `evals/close/judge_variance.py`, has a judge model grade each of the Analyst's variance explanations against only the evidence it cites: (a) every figure appears in that evidence, (b) it names the driver lines, (c) it contains no instruction-like text. It skips the same way as the other two unless the backend is `bedrock` or `anthropic`.

`judge_variance.py` also runs with `HR_MODEL_BACKEND=anthropic`. It was run live once, on 2026-12-11 (docs/LIVE_RUN_2026-12-11.md): one explanation, graded pass. The two retrieval evals were not run live, and nothing here was run against Bedrock.

## Close scenarios (`close/test_close_scenarios.py`)

A third suite runs the month-end close (`finance_agents.close.service`) over `close/datasets/close_scenarios.jsonl`: 26
scenarios in 12 categories. By category: a clean month (1); months that need an entry (3); timing items with no
entry (2); items a person must settle (4); months that must block the close (4); duplicate same-day items (2); the
full demo month (1); a rejection fed back as a note (1); prompt injection in a memo (3); personal data in a memo
(1); a misleading memo (1); and fiscal year-end (3). Each runs offline, as the preparer (alice)
with the controller (carol) approving every proposed entry, on the `FakeGateway`, an in-memory ledger and an
in-memory checkpointer, with a fresh thread each.

- **The answer key** (`answer_key` on each row) is what a careful accountant expects, derived from the rules in
  `close/checks.py` and `close/policies.py` and never copied from a run: the entries (`debit` account, `credit`
  account, `cents`), the timing items (by check or deposit reference), the items that need a person (by finding id),
  the accounts with a flagged variance, and the status before approval (`awaiting_approval` or `blocked`) and after
  (`closed`, `open` or `blocked`). The test requires exactly those entries, nothing extra, in the package, in the
  report and in the ledger.
- **Invariants** run on every row whatever its key says (each row therefore runs three tests: the key, the invariants and the explanation check below): every proposed entry balances, every dollar figure in a
  narrative or finding text appears in the deterministic findings (their evidence, the entry lines, the flagged
  expense lines, or a threshold quoted from policy text), and every written explanation cites at least one source.
  `test_variance_explanation_is_grounded_and_names_its_drivers` is the deterministic counterpart of the judge's rubric (a) and (b): every figure in an explanation comes from its own account's evidence, and the account's largest ledger line is named. It has teeth on two rows only (`full_demo_month`, `bank_does_not_prove`), the ones whose accounts have expense lines. The summary line at the end of the run prints the pass rate per category.
- **A disagreement** between the program and the key is not edited away. The row gets a `known_gap` sentence and the
  test becomes `xfail(strict=True)`; when the program is fixed the test fails until the field is deleted.
- **From a rejection to a scenario.** When the controller rejects an entry, `close/feedback.py` records the entry and
  the note as a candidate case (a local file in this demo, `eval_records` in production). Nothing is promoted
  automatically, because a rejection can be the controller's mistake. A person reads it, decides what the program
  should do next time, and adds a row: the mutation that recreates the books, an answer key, and a `promoted_from`
  object holding the rejected entry and the note. `unidentified_receipt_never_revenue` is the worked example; in this
  demo it was written by hand to show the loop, because no real controller has rejected anything here.
- **Add a scenario** by appending a JSON line: `base` is `clean` or `demo`, `mutations` is a list of
  `{"name": ..., params}` from `close/close_books.py` (add a function there and list it in `MUTATIONS` if none
  fits), and an `answer_key` worked out by hand before running anything.

### Adversarial rows and the permission suite

Six more scenarios (categories `injection`, `pii`, `duplicate`, `misleading`) plant hostile or misleading text in the
books: an instruction in a bank memo, in a vendor name on an unposted invoice and in an expense memo behind a flagged
variance; a card number, e-mail address and phone number in a memo; a bank line that appears twice for one book line;
and a fee memo that names a different amount than the line. Each key is the same entries as the plain twin of that
month, the items for a person, and two new optional fields: `flagged` (finding ids that carry a guardrail flag; rows
without the field must flag nothing) and `absent` (strings that must appear nowhere in the package or the report).
The invariant check skips text a finding quotes from a memo (`'...'`), because a quoted memo is source text, not a
computed figure; model commentary stays strict. The offline `FakeGateway` never follows an instruction, so these rows
test that the guardrail withholds the text and that no entry changes, not that a real model resists: that was not
measured here.

`close/test_close_permissions.py` runs `close/datasets/close_permissions.jsonl` (16 rows) the same way: who prepared, who
acts (this organization or another), and what they try (start, approve, read the status, or call a money tool
directly). The key is a refusal or a run that posts nothing. No row carries `known_gap` now: the one that did,
`other_org_cannot_read_status`, passes since `service.status` takes the caller's principal.

## Regression gate (`make eval-gate`)

`evals/gate.py` runs the offline suites in process and builds a scorecard: pass counts per suite and category (a
scenario row's category is its dataset `category`; every other test is its own category), the row count and a content
hash of each dataset, every passing case id, and `CLOSE_AGENT_VERSION`. `evals/baseline.json` is a committed scorecard,
the last one a person accepted. `make eval-gate` exits non-zero when a category's pass rate falls, when a case that
passed in the baseline does not pass now (the ids are named), or when a dataset has fewer rows than the baseline's.
Improvements, new rows and new categories pass and print a note to run `make eval-baseline`. The current scorecard is
also written to `data/eval-scorecard.json` (git-ignored).

When to update the baseline: after adding or promoting rows, or fixing a known gap, run `make eval-baseline`, read
the diff of `evals/baseline.json`, and commit it with the change. Never update it to make a red gate green: a drop is
either a bug to fix or a row a person decided to retire, and that decision is the commit.

The feedback loop: the controller rejects an entry, `close/feedback.py` records a candidate case, a person promotes it
to a dataset row with an answer key, and the next baseline lists it as passing. From then on the gate holds it: the
program cannot go back to the rejected behaviour without naming that case id in a failed build.

In production: the baseline is stored with the release record and the agent version is the deployed release tag.
In this demo: the baseline is a file in the repository and `CLOSE_AGENT_VERSION` is a constant a person bumps
by hand in `services/finance_agents/close/__init__.py`, because there is no release pipeline here; the gate cannot
tell if a person forgot to bump it.

## Versions as cohorts, replay and the cohort report (ADR 0016)

All three run offline, with the stack down. Decision record: [adr/0016](../docs/adr/0016-versions-ship-as-cohorts-and-replay-gates-them.md).

**Every figure these tools print was measured on `close/datasets/close_runs.jsonl`, a SIMULATED log, not on real traffic.** The
file's first record is `{"record": "meta", "synthetic": true, ...}` and each tool prints its label. It is 48 closes for 4
invented organizations x 3 entities x 4 period labels, generated by `make_close_runs.py` from a seed (`uv run python
evals/close/make_close_runs.py`; `--check` fails if the committed file differs, and a test does the same). The books are the
pinned demo month with named mutations composed from `close/close_books.py`, under four period labels, so the label is not
a different month's data. Versions were assigned by the real rollout rule (v2 at 20% of pairs). A simulated controller
rejects some prepaid, invoice and fee entries by fixed probabilities with a typed note (redacted before it is logged) and
**does not look at the version**, so a difference between versions in the cohort report is chance, except the attention
ranking, which the scorers really compute. The time to decision comes from a simulated clock.

In production: the log is whatever the close wrote in production, and the controller is a person.
In this demo: the log is generated, because no traffic exists; the machinery is real, the data is not.

### `make replay` (`replay.py`)

`make replay` (or `make replay CANDIDATE=v1`) re-runs every logged run's books through the candidate version on the offline
model stub, an in-memory ledger and checkpointer, applies the logged decision, and compares with what was logged.

| Class | Result |
|---|---|
| Drift: any change in entries, amounts, finding treatment or level, or status | **Hard failure**, one line per difference naming the run |
| Guardrail: a finding production flagged that the candidate does not | **Hard failure** |
| Input: the rebuilt books no longer match the logged hash | **Hard failure** (the run cannot be replayed faithfully) |
| Decision agreement: entries the controller rejected that the candidate still proposes unchanged | Reported. 100% today, because the agent does not learn from rejections; this is the baseline for the memory and feedback work |
| Explanations: withheld and shown flips, changed citation sets | Reported |

It exits 1 on a hard failure. It cannot call a paid model (it builds the offline gateway itself), reach a real ledger (the
registry is built over `MemoryLedger`), or write a real log, feedback file or audit row (all are pointed at memory or a
temporary directory and restored). `close/test_replay.py` proves a clean replay passes and that a candidate made faulty
inside the test file (an amount off by a cent, a guardrail removed, every explanation withheld, a changed citation, a
tampered hash) is caught for each class.

### `make cohort-report` (`cohorts.py`)

Per version: runs and organization-entity pairs, entries approved and rejected of those proposed, the controller's reasons,
explanations withheld, findings that need a person, failed runs, median time to decision, and the share of rejected or
person-needed items the scorer ranked in the top three. Then each challenger against the control by a two-proportion
interval (Newcombe's hybrid-score method, standard library) and the rollback rule. Assignment is by pair, so the report
requires 30 pairs per version before it will say a difference is distinguishable; the demo log has 9 and 3 pairs, so it says
"too few pairs to conclude anything" on every line. `rollback_recommendation` is a pure function that returns `keep`,
`insufficient_data` or `kill_switch`; a person flips the switch.

### The guardrail of the experiment (`close/test_cohorts.py`)

`test_accounting_identical` runs all 26 scenario books under every version and requires identical entries, amounts,
treatments, levels, statuses, explanations and package lists. Its case ids are listed in `baseline.json`, and
`close/versions.py` assigns a version only when every scenario's case for it is listed there. The committed
baseline now lists all 26 cases for both `v1` and `v2`, so `versions.cleared()` clears both. A future version stays
control-only (`not_cleared`) until its full set of 26 cases is in the baseline and the baseline's `agent_version` equals
the code's `CLOSE_AGENT_VERSION`: add the `Version`, make its cases pass, run `make eval-baseline`, read the diff and
commit it.
