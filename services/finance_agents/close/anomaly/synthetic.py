"""SYNTHETIC expense history with planted anomalies, and the measurement that picks the default scorer.

Everything here is made up by a seeded generator (`random.Random(seed)`, so the same seed is the same data on every
machine). No figure from this module describes real books.

In production: the scorer is fitted on the entity's own posted history and checked against the anomalies its
    controller later confirms or rejects (ADR 0013).
In this demo: history is synthetic and the labels are the anomalies planted by `_plant`, because there is one real
    month and no confirmed anomalies. The planted kinds were chosen by the author of this file; three of the six
    (duplicate, weekend, near limit) are not visible in the amount alone, so a scorer that reads only the amount
    cannot find them by construction. Read the per-kind table, not only the totals.

Run `uv run --extra ml python -m finance_agents.close.anomaly.synthetic` to print the table.
"""

from __future__ import annotations

import random
import statistics
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

from .features import APPROVAL_LIMIT_CENTS, FEATURES, Line
from .model import fit

DEMO_SEED = 7
KINDS = ("duplicate", "tenfold", "weekend", "new_vendor_big", "annual", "near_limit")
K = 5  # lines looked at per month: the "Worth a look" cap


@dataclass(frozen=True)
class Sample:
    line: Line
    kind: str | None  # None: an ordinary line (which may still be legitimately unusual); else the planted kind


@dataclass(frozen=True)
class _Vendor:
    account: str
    name: str
    median: int  # cents
    sigma: float  # log-normal spread; 0 is a fixed charge
    day: int | None  # posting day; None: any weekday
    lo: int  # lines per month
    hi: int
    seasonal: tuple[tuple[int, float], ...] = ()  # (month, multiplier)
    round_to: int = 100


VENDORS = (
    _Vendor("6000", "Harbor Properties", 400_000, 0.0, 10, 1, 1),
    _Vendor("6100", "Cloudhost", 440_000, 0.06, 15, 1, 1, ((11, 1.1), (12, 1.1))),
    _Vendor("6100", "Seatly", 150_000, 0.05, 3, 1, 1),
    _Vendor("6100", "Domainly", 10_000, 0.1, 22, 0, 2),
    _Vendor("6100", "Toolbox", 2_500, 0.5, None, 3, 8),
    _Vendor("6200", "Dunn & Co", 120_000, 0.45, None, 1, 2, ((3, 1.8), (4, 1.8))),
    _Vendor("6200", "Lexa Legal", 90_000, 0.5, None, 0, 2),
    _Vendor("6300", "PaperCo", 8_000, 0.6, None, 6, 12, (), 500),
    _Vendor("6300", "Staplr", 5_000, 0.5, None, 5, 10, (), 500),
    _Vendor("6900", "First Bank", 3_500, 0.0, 28, 1, 1, (), 1),
)


def _weekday(d: date) -> date:
    return d + timedelta(days=max(0, 7 - d.weekday()) if d.weekday() >= 5 else 0)


def _month_lines(rng: random.Random, first: date) -> list[Line]:
    out: list[Line] = []
    for v in VENDORS:
        season = dict(v.seasonal).get(first.month, 1.0)
        for _ in range(rng.randint(v.lo, v.hi)):
            amount = v.median * season * (rng.lognormvariate(0, v.sigma) if v.sigma else 1.0)
            if v.sigma and rng.random() < 0.02:
                amount *= rng.uniform(2, 3)  # a legitimately large line, which is not an anomaly
            posted = first.replace(day=v.day or rng.randint(1, 28))
            posted = posted if rng.random() < 0.03 else _weekday(posted)  # 3% of lines legitimately post on a weekend
            out.append(Line(v.account, posted, max(round(amount / v.round_to) * v.round_to, 1), v.name))
    if rng.random() < 0.3:  # a legitimate new vendor with an ordinary amount
        v = rng.choice([x for x in VENDORS if x.account in ("6200", "6300")])
        out.append(
            Line(v.account, _weekday(first.replace(day=rng.randint(1, 28))), v.median, f"Misc-{rng.randint(0, 10**6)}")
        )
    return out


def _plant(rng: random.Random, first: date, normal: list[Line], n: int) -> Sample:
    kind = rng.choice(KINDS)
    day = _weekday(first.replace(day=rng.randint(1, 28)))
    src = rng.choice([x for x in normal if x.account != "6900"])
    if kind == "duplicate":
        big = [x for x in normal if x.account in ("6100", "6200", "6300") and x.amount_cents >= 5_000]
        src = rng.choice(big)
        return Sample(
            Line(src.account, _weekday(src.date + timedelta(days=rng.randint(1, 3))), src.amount_cents, src.vendor),
            kind,
        )
    if kind == "tenfold":
        return Sample(Line(src.account, src.date, src.amount_cents * 10, src.vendor), kind)
    if kind == "weekend":
        saturday = src.date + timedelta(days=(5 - src.date.weekday()) % 7 or 7)
        return Sample(Line(src.account, saturday, round(src.amount_cents * rng.uniform(0.9, 1.1)), src.vendor), kind)
    if kind == "new_vendor_big":
        return Sample(Line("6200", day, round(120_000 * rng.uniform(4, 6) / 100) * 100, f"NewCo-{n}"), kind)
    if kind == "annual":
        return Sample(Line("6100", day, round(150_000 * rng.uniform(0.5, 2) / 100) * 100, f"AnnualCo-{n}", 12), kind)
    return Sample(
        Line("6200", day, rng.randrange(int(0.95 * APPROVAL_LIMIT_CENTS), APPROVAL_LIMIT_CENTS, 5_000), "Lexa Legal"),
        kind,
    )


def generate(seed: int, start: date, month_count: int, planted_per_month: tuple[int, int] = (1, 2)) -> list[Sample]:
    """`month_count` months from `start`, about thirty lines a month, with 1-2 planted anomalies in each."""
    rng, out = random.Random(seed), []
    for k in range(month_count):
        year, month = divmod(start.year * 12 + start.month - 1 + k, 12)
        first = date(year, month + 1, 1)
        normal = _month_lines(rng, first)
        out += [Sample(x, None) for x in normal]
        out += [_plant(rng, first, normal, 100 * k + j) for j in range(rng.randint(*planted_per_month))]
    return sorted(out, key=lambda s: s.line.date)


def demo_history(entity: str, period: str) -> tuple[list[Line], str]:
    """24 synthetic months before `period` for the demo entity; nothing for any other entity."""
    if entity != "acme-us":
        return [], "none"
    year, month = int(period[:4]), int(period[5:])
    index = year * 12 + month - 1 - 24
    start = date(index // 12, index % 12 + 1, 1)
    data = generate(DEMO_SEED, start, 24)
    return [s.line for s in data], f"synthetic: seeded generator, seed {DEMO_SEED}, 24 months, not real books"


# ---------- the measurement ----------
@dataclass(frozen=True)
class Result:
    precision: float  # of the K lines shown each test month, the share that were planted
    recall: float  # of the planted anomalies in the test months, the share shown
    random_precision: float  # what showing K random lines would give, on this seed
    found: Counter[str]
    planted: Counter[str]


def evaluate(
    seed: int, scorer: str, columns: tuple[str, ...] = FEATURES, train_months: int = 16, month_count: int = 24
) -> Result:
    """Fit on the first `train_months` (planted anomalies included, unlabelled: real history is dirty too), then
    score each later month with the fit fixed. A time split: nothing from a later month reaches an earlier fit."""
    start = date(2024, 1, 1)
    data = generate(seed, start, month_count)
    cut = date(2024 + train_months // 12, train_months % 12 + 1, 1)
    train = [s.line for s in data if s.line.date < cut]
    model = fit(train, scorer, "synthetic", columns)
    prior, found, planted, share = list(train), Counter[str](), Counter[str](), []
    for k in range(train_months, month_count):
        year, month = divmod(2024 * 12 + k, 12)
        batch = [s for s in data if (s.line.date.year, s.line.date.month) == (year, month + 1)]
        scores = model.lines([s.line for s in batch], prior)
        order = sorted(range(len(batch)), key=lambda i: -(scores[i] or {"score": 0})["score"])
        shown = {i for i in order[:K]}
        share.append(sum(s.kind is not None for s in batch) / len(batch))
        for i, s in enumerate(batch):
            if s.kind:
                planted[s.kind] += 1
                found[s.kind] += i in shown
        prior += [s.line for s in batch]
    tested = month_count - train_months
    return Result(
        sum(found.values()) / (K * tested),
        sum(found.values()) / sum(planted.values()),
        statistics.mean(share),
        found,
        planted,
    )


def _cell(xs: list[float]) -> str:
    return f"{statistics.mean(xs):.2f} ({min(xs):.2f}-{max(xs):.2f})"


def table(seeds: range = range(10)) -> str:
    from .model import _isolation_forest

    rows: list[tuple[str, str, tuple[str, ...]]] = [("baseline (amount only)", "baseline", FEATURES)]
    if _isolation_forest():
        rows += [
            ("isolation_forest, amount only", "isolation_forest", ("z",)),
            ("isolation_forest, all features", "isolation_forest", FEATURES),
        ]
    lines = [
        f"SYNTHETIC data, seeds {seeds.start}-{seeds.stop - 1}, fit on 16 months, scored on the next 8, top {K}/month",
        f"{'scorer':34} {'precision@5 mean (min-max)':>28} {'recall@5 mean (min-max)':>26}",
    ]
    results = {name: [evaluate(s, scorer, cols) for s in seeds] for name, scorer, cols in rows}
    rand = [r.random_precision for r in next(iter(results.values()))]
    lines.append(f"{'random order (reference)':34} {_cell(rand):>28}")
    for name, rs in results.items():
        lines.append(f"{name:34} {_cell([x.precision for x in rs]):>28} {_cell([x.recall for x in rs]):>26}")
    lines.append("recall by planted kind (pooled over seeds):")
    for name, rs in results.items():
        found, planted = sum((x.found for x in rs), Counter[str]()), sum((x.planted for x in rs), Counter[str]())
        lines.append(f"  {name:32} " + "  ".join(f"{k} {found[k]}/{planted[k]}" for k in KINDS))
    return "\n".join(lines)


if __name__ == "__main__":
    print(table())
