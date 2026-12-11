# Architecture decision record (ADR) 0016: agent versions ship as cohorts, and a replay of logged runs gates them

Status: accepted · 2026-12

## Context

The close agent changes between releases in ways that should not touch accounting: which scorer orders the controller's
attention (ADR 0013), and later the Analyst's prompt template or a model route. The scenario regression gate
(`evals/gate.py`, [CLOSE.md](../CLOSE.md) section 16) proves a release still gets the answer key right on 23 invented
months. It cannot say whether the release changes what controllers see on the months that really happened, or whether
controllers like it. Releasing to everyone at once finds that out on every customer at the same time.

## Decision

Three gates, in this order, each cheaper and less informative than the next. A version passes the first before it may
face the second, and the second before the third.

1. **Scenario regression gate.** Unchanged. A version enters the gate through `evals/close/test_cohorts.py`
   `test_accounting_identical`, which runs every scenario book under the version and requires the entries, amounts, finding
   treatments and levels, statuses, explanations and the package's lists of items to be identical to the control's. The
   baseline lists each passing case, and `versions.cleared(baseline)` allows a version only when every scenario's case for
   it is listed and the baseline is for this code's `CLOSE_AGENT_VERSION`. A version the baseline does not list is never
   assigned (`not_cleared`, control runs instead). A difference in accounting is a bug in the version definition, not a
   result of the experiment.
2. **Replay of the run log** (`evals/close/replay.py`, `make replay`). Every finished close writes one record
   (`close/runlog.py`): organization id, entity, period, version and cohort, a reference to the books and their content
   hash, the outcome as ids, accounts and cents, the controller's decision with redacted notes, and the decision time. The
   replay rebuilds each run's books, runs the candidate on the offline model stub, applies the logged decision, and fails
   (exit 1) on drift in entries, amounts, treatments, levels or status, on a guardrail flag production raised that the
   candidate does not, and on books that no longer match their logged hash. It reports, without failing, how many entries
   the controller rejected are still proposed unchanged, and which explanations flipped between withheld and shown or
   changed their citations.
3. **Cohort rollout with a kill switch** (`close/versions.py`, `evals/close/cohorts.py`, `make cohort-report`). A rollout table
   gives a challenger a percentage of organization-entity pairs by hash, with per-organization pins and a kill switch that
   sends everyone to the control. `start_close` assigns once and stores the answer in the run's state; a retry and the
   decision days later read the stored answer, never the table. The version and cohort ride on the report, the root span
   (`close.release_version`, `close.release_cohort`) and the run log. The cohort report computes approval and rejection
   rates, withheld explanations, items needing a person, time to decision and whether problem items ranked in the top
   three, per version, with a two-proportion interval (Newcombe's hybrid-score method, standard library). A pure function,
   `rollback_recommendation`, returns `kill_switch` when the challenger's withheld-explanation share or failed-run share
   exceeds the control's by more than a margin over a minimum sample. It recommends; a person flips the switch.

What a version may hold: choices that cannot change accounting. Today that is the attention scorer: v1 (control) is
`isolation_forest`, today's measured default, so a close with no rollout table is unchanged; v2 is `baseline`, the
dependency-free scorer, a real release question because it would let the image drop scikit-learn. An explicit
`HR_ATTENTION_SCORER` pins every run to that scorer and so makes the experiment inert; operators who set it have chosen.
The scorer reaches `anomaly.ranker_for` through a context variable, not a global, so two closes of different versions in one
process never see each other's choice.

In production: the rollout table lives in a feature-flag service with an audit trail; the log is an append-only stream to
object storage with a retention policy; the replay runs on a shadow deployment against snapshot ledgers; "cleared" is a
field of the release record; and the interval is computed per organization-entity pair once there are enough pairs.
In this demo: the table is a dataclass or the `HR_CLOSE_ROLLOUT` environment variable, the log is a local JavaScript Object Notation (JSON) Lines file
(`HR_CLOSE_RUN_LOG`), the replay runs in process, and "cleared" is read from the case ids in `evals/baseline.json`, because
there is no flag service, stream, shadow environment or release record here.

## How the gates compose

| Gate | Asks | Data | Fails when | Cost of being wrong |
|---|---|---|---|---|
| Scenario regression | Is the answer key still right, and is accounting the same under each version? | 23 invented months | A category falls, a passing case stops passing, a dataset shrinks | None: it runs before merge |
| Replay | Does this release change what the logged runs produced? | The run log (simulated here) | Drift, a lost guardrail flag, books that changed | None: nothing reaches a controller |
| Cohort rollout | Do controllers do something different with it, and is it hurting? | A share of live pairs | The rule recommends the kill switch; a person acts | Bounded by the percentage and by the kill switch |

The gates reinforce each other. The replay is only as good as the log, and the log carries the version, so a rollout feeds
the next replay. The cohort verdict needs many organization-entity pairs, so the first two gates carry most of the weight
for a long time.

## Alternatives

- **A version that changes accounting rules.** Rejected. Money rules (`close/checks.py`) are code that two careful
  accountants agree on; they change by a reviewed commit and the scenario gate, never by a percentage of customers.
- **Assign per run.** Rejected: one entity would see two versions in successive months, and its controller's decisions
  would mix them. Assignment is per organization and entity, and sticky.
- **Assign by random draw at start.** Rejected: not reproducible, and a retried start could land in another cohort.
- **Read the table again at decision time.** Rejected: a ramp or kill switch between the package and the decision would
  change the version under a controller midway; the stored assignment is the version that prepared the package.
- **Automatic rollback.** Rejected for now: a rule with a stated margin and no measured threshold should not act alone on
  money software. The function returns a recommendation and the kill switch stays a person's.
- **Store the books in the run log.** Rejected: books hold vendor names and memos. The log holds a reference and a hash;
  a replay that cannot rebuild the books fails loudly.
- **Replay by comparing text.** Rejected: explanations are compared as withheld or shown and by citation set, because their
  wording is not a contract; accounting is compared exactly.

## Consequences

- Adding a version means adding a `Version` in `close/versions.py`, running `make eval-baseline` after the scenario cases
  pass for it, and reading the baseline diff. Until then the version is never assigned.
- A close's record is written at the report node, at least once: a replayed node writes twice, so readers dedupe on `run`.
  A sink failure is logged as a warning and never changes the close.
- Entries are matched across runs by the finding they settle and their lines, not by id: the id also hashes the
  organization's slug and the memo, which a replay does not hold.
- The replay isolates the controller memory (ADR 0015) and the attention history so one replay cannot teach another. When
  memory starts showing earlier rejections as evidence, the decision-agreement rate may move; that move is what the metric
  is for.
- Assignment is by pair, so the sample that counts is the number of pairs, not runs. The report states a minimum of 30
  pairs per version before it will call a difference distinguishable, and says so when it is not met.
- Proven by `tests/test_close_versions.py`, `tests/test_close_runlog.py`, `evals/close/test_cohorts.py` and `evals/close/test_replay.py`.

## What is simulated

Everything the data says. The traffic: `evals/close/datasets/close_runs.jsonl` is 48 closes generated by `evals/close/make_close_runs.py`
from a seed, on the pinned demo month with named mutations, under made-up organization and entity names and four period
labels (the books are the same demo month under each label). The controller: a fixed policy that rejects some prepaid,
invoice and fee entries by chance and types a note, and does not look at the version, so any difference between versions
in the cohort report is chance, or the scorer's own ranking, which is computed for real. The clock: the time between a
package and its decision is drawn from a distribution in the generator, not observed. The model: the offline stub, so no
explanation was written by a language model. No figure in the cohort report or the replay says anything about real
controllers, real books or real model behaviour.
