"""What a version rollout measures, from the run log, and the rule that recommends rolling it back.

    uv run python evals/close/cohorts.py [path/to/close_runs.jsonl]      # make cohort-report

Per version it counts, from `close_run` records (services/finance_agents/close/runlog.py): runs and the
organization-entity pairs they came from, proposed entries approved and rejected (with the controller's reasons),
explanations withheld, findings that need a person, the controller's time to decide, and, for the attention scorer,
how often a rejected or person-needed item was ranked in the top k. Then it compares each challenger with the control
by a two-proportion interval (Newcombe's hybrid-score method, standard library only) and says plainly whether a
difference is distinguishable.

Two honest limits are built in. Assignment is by organization and entity, so runs of one pair are NOT independent: the
sample size that counts is the number of pairs, and a verdict needs `MIN_PAIRS` of them in each version. The interval
treats entries as independent anyway, so it is narrower than the truth; that is why it is never reported alone.

`rollback_recommendation` is a pure function that RECOMMENDS the kill switch; a person flips it (ADR 0016).

In production: the same counts come from the run log in the warehouse, over weeks of real closes, with the interval
    computed per pair (a cluster-robust method) once there are enough pairs.
In this demo: they come from `evals/close/datasets/close_runs.jsonl`, a SIMULATED log (evals/close/make_close_runs.py),
    and the simulated controller ignores the version, so any difference printed is chance, because no real
    controller exists.
"""

from __future__ import annotations

import json
import math
import statistics
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_LOG = Path(__file__).resolve().parent / "datasets" / "close_runs.jsonl"
CONTROL = "v1"
ATTENTION_K = 3  # "top k": the three items a controller would open first
MIN_PAIRS = 30  # shortcut: a rule of thumb for clustered data, not a power calculation; upgrade with one
Z95 = 1.959964


@dataclass
class Stats:
    version: str
    runs: int = 0
    pairs: set[tuple[str, str]] = field(default_factory=set)
    failed: int = 0
    proposed: int = 0
    approved: int = 0
    rejected: int = 0
    reasons: Counter[str] = field(default_factory=Counter)
    explanations: int = 0
    withheld: int = 0
    needs_a_person: int = 0
    decision_seconds: list[float] = field(default_factory=list)
    attention_items: int = 0
    attention_hits: int = 0


def load(path: Path = DEFAULT_LOG) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    meta = next((r for r in rows if r.get("record") == "meta"), {})
    return meta, [r for r in rows if r.get("record") == "close_run"]


def stats(records: list[dict[str, Any]]) -> dict[str, Stats]:
    out: dict[str, Stats] = {}
    for r in records:
        s = out.setdefault(r["release"]["version"], Stats(r["release"]["version"]))
        entries, findings = r["outcome"]["entries"], r["outcome"]["findings"]
        decision = r["decision"] or {"approved": [], "rejected": {}}
        s.runs += 1
        s.pairs.add((r["organization"], r["entity"]))
        s.failed += r["outcome"]["status"] == "failed"
        s.proposed += len(entries)
        s.approved += len(decision["approved"])
        s.rejected += len(decision["rejected"])
        s.reasons.update(decision["rejected"].values())
        s.explanations += len(r["explanations"])
        s.withheld += sum(not x["grounded"] for x in r["explanations"])
        human = {f["id"] for f in findings if f["treatment"] == "human"}
        s.needs_a_person += len(human)
        if r["timings"]["decision_seconds"] is not None:
            s.decision_seconds.append(r["timings"]["decision_seconds"])
        source = {e["id"]: e["source"] for e in entries}
        problems = human | {source[i] for i in decision["rejected"] if i in source}
        ranked = r["attention_ranked"]
        scored = [p for p in problems if p in ranked]  # an item the scorer did not rank says nothing about the scorer
        s.attention_items += len(scored)
        s.attention_hits += sum(ranked.index(p) < ATTENTION_K for p in scored)
    return out


# ---------- the interval ----------
def wilson(x: int, n: int, z: float = Z95) -> tuple[float, float]:
    p = x / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return centre - half, centre + half


def newcombe(x1: int, n1: int, x2: int, n2: int) -> tuple[float, float, float]:
    """(p1 - p2, lower, upper): the 95% interval for a difference of two proportions, from the Wilson intervals."""
    p1, p2 = x1 / n1, x2 / n2
    l1, u1 = wilson(x1, n1)
    l2, u2 = wilson(x2, n2)
    d = p1 - p2
    return d, d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2), d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)


def verdict(control: tuple[int, int], challenger: tuple[int, int], pairs: tuple[int, int]) -> str:
    """control and challenger are (events, trials); pairs is how many organization-entity pairs each side has."""
    if min(control[1], challenger[1]) == 0:
        return "no data on one side"
    d, lo, hi = newcombe(challenger[0], challenger[1], control[0], control[1])
    shown = f"challenger minus control {100 * d:+.1f} points, 95% interval {100 * lo:+.1f} to {100 * hi:+.1f}"
    if min(pairs) < MIN_PAIRS:
        return f"too few pairs to conclude anything ({pairs[0]} and {pairs[1]}, {MIN_PAIRS} needed each); {shown}"
    return ("distinguishable: " if lo > 0 or hi < 0 else "not distinguishable: ") + shown


# ---------- the rollback rule ----------
@dataclass(frozen=True)
class Recommendation:
    action: str  # keep | insufficient_data | kill_switch
    reasons: tuple[str, ...]


def _rate(x: int, n: int) -> float | None:
    return x / n if n else None


def rollback_recommendation(
    control: Stats, candidate: Stats, *, margin: float = 0.10, min_runs: int = 30
) -> Recommendation:
    """Recommend the kill switch when the candidate's share of withheld explanations, or of failed runs, is above the
    control's by more than `margin`, once both have at least `min_runs` runs. It only recommends; a person flips the
    switch (close/versions.py `Rollout.kill_switch`). shortcut: the margin and minimum are stated defaults, not measured
    thresholds; set them from the control's own run-to-run spread once there is a real log."""
    if min(control.runs, candidate.runs) < min_runs:
        return Recommendation(
            "insufficient_data", (f"needs {min_runs} runs on each side; {control.runs} and {candidate.runs}",)
        )
    reasons = []
    for name, (cx, cn), (nx, nn) in (
        (
            "withheld explanations",
            (control.withheld, control.explanations),
            (candidate.withheld, candidate.explanations),
        ),
        ("failed runs", (control.failed, control.runs), (candidate.failed, candidate.runs)),
    ):
        c, n = _rate(cx, cn), _rate(nx, nn)
        if c is not None and n is not None and n > c + margin:
            reasons.append(
                f"{name}: {100 * n:.1f}% against the control's {100 * c:.1f}% (margin {100 * margin:.0f} points)"
            )
    return Recommendation("kill_switch" if reasons else "keep", tuple(reasons))


# ---------- the report ----------
def _pct(x: int, n: int) -> str:
    return f"{x}/{n} ({100 * x / n:.0f}%)" if n else "0/0"


def report(meta: dict[str, Any], records: list[dict[str, Any]]) -> str:
    by = stats(records)
    names = [CONTROL, *sorted(v for v in by if v != CONTROL)]
    names = [v for v in names if v in by]
    out = [
        f"Cohort report over {len(records)} logged runs. DATA: {meta.get('label', 'a run log of unknown origin')}",
        "Every figure below was measured on that log, not on real traffic.",
        "",
        f"{'metric':44}" + "".join(f"{n + (' (control)' if n == CONTROL else ''):>24}" for n in names),
    ]

    def row(label: str, cell: Any) -> None:
        out.append(f"{label:44}" + "".join(f"{cell(by[n]):>24}" for n in names))

    row("runs / organization-entity pairs", lambda s: f"{s.runs} / {len(s.pairs)}")
    row("entries approved of proposed", lambda s: _pct(s.approved, s.proposed))
    row("entries rejected of proposed", lambda s: _pct(s.rejected, s.proposed))
    row("explanations withheld", lambda s: _pct(s.withheld, s.explanations))
    row("findings that need a person (total)", lambda s: str(s.needs_a_person))
    row("failed runs", lambda s: _pct(s.failed, s.runs))
    row("time to decision, median (simulated clock)", lambda s: _hours(s.decision_seconds))
    row(f"problem items ranked in the top {ATTENTION_K}", lambda s: _pct(s.attention_hits, s.attention_items))
    out += ["", "Controller's reasons for rejecting:"]
    for n in names:
        out += [f"  {n}: {count} x {text}" for text, count in sorted(by[n].reasons.items())] or [f"  {n}: none"]
    ctl = by[CONTROL]
    for n in names[1:]:
        c = by[n]
        out += ["", f"{n} against the control:"]
        for label, a, b in (
            ("approval rate", (c.approved, c.proposed), (ctl.approved, ctl.proposed)),
            ("withheld-explanation share", (c.withheld, c.explanations), (ctl.withheld, ctl.explanations)),
            (
                f"top-{ATTENTION_K} hit rate",
                (c.attention_hits, c.attention_items),
                (ctl.attention_hits, ctl.attention_items),
            ),
        ):
            out.append(f"  {label}: {verdict(b, a, (len(ctl.pairs), len(c.pairs)))}")
        rec = rollback_recommendation(ctl, c)
        out.append(f"  rollback rule: {rec.action}" + "".join(f"; {r}" for r in rec.reasons))
        out.append("  (a recommendation for a person; nothing here flips the kill switch)")
    return "\n".join(out)


def _hours(seconds: list[float]) -> str:
    return f"{statistics.median(seconds) / 3600:.1f} h (n={len(seconds)})" if seconds else "none"


def main(argv: list[str]) -> int:
    meta, records = load(Path(argv[0]) if argv else DEFAULT_LOG)
    print(report(meta, records))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
