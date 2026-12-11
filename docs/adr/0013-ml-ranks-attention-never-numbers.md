# Architecture decision record (ADR) 0013: machine learning ranks the controller's attention; it produces attention scores only

Status: accepted · 2026-12

## Context

The close's variance review is a fixed threshold (`checks.flux`: at least $1,000.00 and at least 10% against the prior
month). That rule is right to stay: two careful accountants get the same answer, so it is code. It says nothing about
order. A controller's scarce resource is attention: which flagged item to open first, and whether any line nobody
flagged looks odd. The two rules in [CLOSE.md](../CLOSE.md) still bind: the model never originates or calculates an accounting amount or a journal line (it may repeat figures that code computed as evidence; code withholds an explanation with a figure, sign or rise or fall the evidence lacks, and a verifier model checks what code does not, as CLOSE.md states), the ranking model produces attention scores only, never an accounting amount, an entry or a status, and anything
two careful accountants would compute the same way is code.

## Decision

A small statistical scorer (the package `close/anomaly/`) produces one thing: a score and plain-words reasons for where to look
first. It never creates, changes or blocks an entry, a finding, a figure or a status, and the threshold still decides
what is flagged.

- **Two scorers behind one function (`fit`).** `baseline` is pure Python: the median and median absolute deviation (MAD)
  of the log amount, per account, and per vendor once a vendor has five lines. `isolation_forest` is scikit-learn's
  IsolationForest over seven features derived from the books: that robust z, weekend posting, just under the approval
  limit, first payment to a vendor, same amount to the same vendor within 7 days, a service period longer than one month
  expensed in one, and day of month. scikit-learn is the optional extra `ml`, never a core dependency, and is imported
  lazily. Without it the close runs identically and the package says "no score" with a note.
- **Where it shows.** Flagged variances and prepaid reclass findings gain an optional `attention` field (score,
  percentile against the fitted history, reasons). Up to five unflagged lines with at least one unusual feature appear
  under `review.worth_a_look`, labelled as a model's suggestion that changes nothing. The package records the scorer's
  name, version, the history's size, a hash of the history and where it came from. `HR_ATTENTION_SCORER=off` removes all
  of it; a test diffs the package without the attention fields with the scorer on, off and missing and requires them
  byte-identical.
- **Reasons are code, not prose.** Each reason is built from a feature and a figure computed from the books or the
  history ("10.0x Lexa Legal's typical line ($894.50)", "first payment to NewCo", "posted on a Saturday"). No language
  model writes or ranks anything here. For the forest the reasons name the inputs that are individually unusual; they are
  not the forest's own attribution of its score.
- **The default is the measured winner.** On the synthetic data below the forest beat the baseline on every one of ten
  seeds, so `DEFAULT_SCORER` is `isolation_forest`. A test pins that: if a change makes the baseline win, the default and
  this record change together.
- **No model file is ever loaded.** A pickled model is code that runs when it is loaded, so none is written or read. The
  scorer is fitted at start-up from the history; there are no parameters worth persisting. Quantization or compression is not applicable to a model this small (under a thousand rows, 200 shallow trees),
  so it was not done.

In production: fit on the entity's own posted ledger history (the last 24 months), refit each close, and calibrate against
    the anomalies its controller confirmed.
In this demo: fit on synthetic history from a seeded generator (`close/anomaly/synthetic.py`), because there is one real
    month and no confirmed anomalies. The demo's package says `synthetic` next to the scorer.

## Measurement

Synthetic data only; the numbers say nothing about real books. The generator makes 24 months of about thirty lines a month
across five accounts, with seasonality, legitimately unusual lines (large, weekend, new vendor) and 1 to 2 planted
anomalies a month of six kinds. Fit on the first 16 months (planted anomalies included and unlabelled, as real history is
dirty), then score each of the next 8 months with the fit fixed. Each month the top five lines are "shown". Ten seeds
(0 to 9). The planted kinds were chosen by the author, and three (duplicate, weekend, just under the limit) are invisible
to a scorer that reads only the amount, so the amount-only rows are weaker on them by construction.

| Scorer | Precision at 5, mean (min-max) | Recall at 5, mean (min-max) |
|---|---|---|
| Random order (reference) | 0.05 (0.03-0.06) | |
| Baseline, amount only | 0.22 (0.15-0.33) | 0.71 (0.58-0.81) |
| Isolation forest, amount only | 0.18 (0.10-0.23) | 0.57 (0.33-0.75) |
| Isolation forest, all features | 0.30 (0.20-0.35) | 0.96 (0.88-1.00) |

Precision is capped near 0.3 because only about 1.5 lines a month are planted and five are shown. Recall by planted kind,
pooled over seeds (found/planted): the forest on all features found duplicates 16/16, weekend 22/22, just under the
limit 24/24, annual charge 17/17, new vendor 28/29 and tenfold 14/18; the baseline found tenfold 18/18, annual 17/17,
new vendor 27/29, just under the limit 21/24, weekend 5/22 and duplicates 1/16. The forest on the amount alone is not
better than the baseline, so its win comes from the added features, not the algorithm; and it finds fewer tenfold lines
than the baseline (14/18 against 18/18). Reproduce with `uv run --extra ml python -m finance_agents.close.anomaly.synthetic`.
`tests/test_close_anomaly.py` prints this table and asserts loose floors (more than twice the random precision, recall
above 0.4 for the baseline and 0.6 for the forest): they catch breakage and are not a performance claim.

Not measured: account-month (variance) ranking, which has no labels; speed; behaviour on real books; the effect on a
controller's time.

## Alternatives

- **Thresholds only.** Keeps everything deterministic and is the status quo. It cannot order flagged items or notice an
  unflagged duplicate, a weekend posting or a first payment to a vendor. The threshold stays; this adds order beside it.
- **A language model picking anomalies.** It would invent reasons and figures, breaks the number rule, is not
  reproducible, and cannot be tested against planted anomalies cheaply. Rejected.
- **A supervised classifier.** There are no labels: a close has no record of which lines were truly wrong, and training on
  planted synthetic anomalies would learn the generator. Not without confirmed labels (see below).
- **Letting the score flag or block.** A statistical score has no accountable rule behind it; a hidden false negative would
  look like a clean close. The score only orders and suggests.

## Consequences

- A new optional dependency (scikit-learn, with numpy, scipy and joblib) behind the `ml` extra; the baseline needs none.
- A worth-a-look list can be wrong in both directions. Its label says it changes nothing, and the threshold's flags are
  unaffected by it.
- Vendors in the demo are matched by name in the memo (`ExpenseLine` has no vendor field); production reads a vendor
  identifier.
- Memos are never copied into the suggestion list: they are typed by outsiders, and the close guards them only where a
  model reads them.
- Bank and payables findings are not scored (they are not expense lines); that is a limit, not a decision.

## How decisions become labels later

The controller already approves or rejects each entry with a note (`close/feedback.py`). Recording, for each suggested
line and each flagged variance, whether the controller opened it and what they concluded (an error, a timing item, fine)
gives confirmed labels from real work. Once an entity has enough of them, compare the scorers on those labels with the
same time-split measurement, and only then consider a supervised model or per-entity thresholds. Until then the
unsupervised score stays a ranking.
