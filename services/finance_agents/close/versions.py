"""Agent versions as cohort experiments: a version is a named, frozen bundle of release-time choices, and a
rollout table decides, once per organization and entity, which version runs. ADR 0016 is the decision record.

A version may hold only what can differ between releases WITHOUT touching accounting: here, the attention scorer
(close/anomaly.py, ADR 0013), which orders a controller's attention and changes no entry, amount, finding treatment,
finding level or status. That is the guardrail of the experiment, and `evals/suites/test_cohorts.py` proves it on every
scenario book. A version that fails it is a bug in the version definition, not a result.

  v1  attention scorer isolation_forest   the control: today's measured default, so a close with no rollout is unchanged
  v2  attention scorer baseline           the challenger: pure Python, so a deployment could drop scikit-learn

Assignment is a pure function of (organization, entity, rollout table, which versions the regression gate cleared):
  1. kill switch on          -> control, whoever else is named below
  2. the organization is pinned -> its pinned version
  3. otherwise a hash of organization + entity falls in one of 100 buckets; the first `percent` buckets are the
     challenger's. Raising the percentage only adds buckets, so no entity ever moves back to control by a ramp-up.
  4. a version the regression gate's baseline does not list as passing is never assigned: control, reason `not_cleared`
`graph.start_close` assigns once and stores the answer in the run's state; `decide` days later reads the stored answer
and never asks the table again.

In production: the rollout table lives in a feature-flag service (Amazon Web Services (AWS) AppConfig) with an audit
    trail and a kill switch a person flips, and the release record names the versions the gate cleared. In this demo:
    the table is a dataclass set with `configure()` or the HR_CLOSE_ROLLOUT setting (JSON), and "cleared"
    is read from evals/baseline.json, because there is no flag service or release pipeline here."""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..config import settings
from . import CLOSE_AGENT_VERSION

log = logging.getLogger(__name__)

BASELINE = Path(__file__).resolve().parents[3] / "evals" / "baseline.json"
SCENARIOS = "close_scenarios.jsonl"
BUCKETS = 100


@dataclass(frozen=True)
class Version:
    name: str
    attention_scorer: str  # baseline | isolation_forest | off (anomaly.ranker_for)
    note: str


CONTROL = "v1"
VERSIONS: dict[str, Version] = {
    v.name: v
    for v in (
        Version("v1", "isolation_forest", "the control: the measured default scorer (ADR 0013)"),
        Version("v2", "baseline", "the challenger: the dependency-free scorer, so the image could drop scikit-learn"),
    )
}


@dataclass(frozen=True)
class Rollout:
    percent: Mapping[str, int] = field(default_factory=dict)  # challenger version -> share of the 100 buckets
    pins: Mapping[str, str] = field(default_factory=dict)  # organization id -> version
    kill_switch: bool = False  # everyone to the control, whatever else is set

    def __post_init__(self) -> None:
        unknown = {*self.percent, *self.pins.values()} - set(VERSIONS)
        if unknown or CONTROL in self.percent or not 0 <= sum(self.percent.values()) <= BUCKETS:
            raise ValueError(f"bad rollout table: unknown {sorted(unknown)}, percent {dict(self.percent)}")


@dataclass(frozen=True)
class Assignment:
    version: str
    cohort: str  # "control" | "challenger"
    reason: str  # kill_switch | pinned | rollout | outside_rollout | not_cleared | no_experiment
    bucket: int

    def state(self) -> dict[str, Any]:
        return asdict(self)


def bucket(org_id: str, entity: str) -> int:
    """Stable across processes and releases (a hash, never Python's per-process `hash`): same pair, same bucket."""
    return int(hashlib.sha256(f"{org_id}\x00{entity}".encode()).hexdigest(), 16) % BUCKETS


def assign(org_id: str, entity: str, rollout: Rollout, cleared: set[str]) -> Assignment:
    b = bucket(org_id, entity)

    def result(version: str, reason: str) -> Assignment:
        if version != CONTROL and version not in cleared:
            version, reason = CONTROL, "not_cleared"
        return Assignment(version, "control" if version == CONTROL else "challenger", reason, b)

    if rollout.kill_switch:
        return result(CONTROL, "kill_switch")
    if pinned := rollout.pins.get(org_id):
        return result(pinned, "pinned")
    start = 0
    for version, pct in sorted(rollout.percent.items()):  # challengers take consecutive bucket ranges
        if start <= b < start + pct:
            return result(version, "rollout")
        start += pct
    return result(CONTROL, "outside_rollout" if rollout.percent else "no_experiment")


def cleared(baseline: Mapping[str, Any]) -> set[str]:
    """Versions the regression gate's baseline lists as passing: every scenario's `test_accounting_identical` case for
    that version is in `passing`, and the baseline is for this code's agent version. The control is always cleared: it
    is what the baseline measures. A missing or stale baseline clears the control only (fail closed).
    shortcut: read from the case ids, so the gate needs no change; a release record naming the cleared versions replaces
    this when the gate records one."""
    out = {CONTROL}
    if baseline.get("agent_version") != CLOSE_AGENT_VERSION:
        return out
    rows = baseline.get("datasets", {}).get(SCENARIOS, {}).get("rows", 0)
    passing = baseline.get("passing", [])
    for name in VERSIONS:
        prefix = f"test_cohorts.py::test_accounting_identical[{name}-"
        if rows and sum(p.startswith(prefix) for p in passing) >= rows:
            out.add(name)
    return out


def load_baseline(path: Path = BASELINE) -> dict[str, Any]:
    try:
        return dict(json.loads(path.read_text()))
    except (OSError, ValueError):
        return {}


def rollout_from_env() -> Rollout:
    """settings.hr_close_rollout (HR_CLOSE_ROLLOUT) = {"percent": {"v2": 20}, "pins": {"<org id>": "v1"},
    "kill_switch": false}. Unset means no
    experiment is running; a table that does not parse sends everyone to the control and says so."""
    raw = settings.hr_close_rollout
    try:
        return Rollout(**json.loads(raw)) if raw else Rollout()
    except (TypeError, ValueError) as e:
        log.warning("HR_CLOSE_ROLLOUT is not a valid rollout table (%s); every close runs the control", e)
        return Rollout(kill_switch=True)


_rollout: Rollout | None = None
_cleared: Callable[[], set[str]] | None = None


def configure(rollout: Rollout | None = None, cleared_versions: Callable[[], set[str]] | None = None) -> None:
    """Tests and a deployment inject the table and the gate's answer; no arguments restores the defaults."""
    global _rollout, _cleared
    _rollout, _cleared = rollout, cleared_versions


def release_for(org_id: str, entity: str) -> Assignment:
    cleared_now = _cleared() if _cleared else cleared(load_baseline())
    return assign(org_id, entity, _rollout or rollout_from_env(), cleared_now)


# ---------- applying a version to one run ----------
_scorer: ContextVar[str | None] = ContextVar("close_version_scorer", default=None)


def scorer_override() -> str | None:
    """The attention scorer of the version running in this task, or None outside a version. A context variable, not a
    global setting, so two closes of different versions in one process never see each other's choice."""
    return _scorer.get()


@contextmanager
def applied(version: str) -> Iterator[None]:
    token = _scorer.set(VERSIONS[version].attention_scorer)
    try:
        yield
    finally:
        _scorer.reset(token)
