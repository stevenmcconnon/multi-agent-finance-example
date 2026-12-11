"""The close's number gate (presentation.number_gate): what code proves about a model's explanation before any verifier
reads it, and the limits it states (pinned here, so a change in what it catches is a visible change)."""

from __future__ import annotations

from uuid import NAMESPACE_URL, uuid5

import pytest
from close_helpers import _LaxVerifier
from finance_agents.close.agents.analyst import Analyst
from finance_agents.close.presentation import number_gate
from finance_agents.contracts import Citation

# Evidence sentences exactly as analyst._evidence builds them (presentation.usd for money, an unsigned percentage).
FELL = (
    "Software expense was $9,000.00 in 2026-11 against $10,000.00 in the prior month, a change of -$1,000.00 (10.0%)."
)
ROSE = "Software expense was $8,100.00 in 2026-11 against $5,000.00 in the prior month, a change of +$3,100.00 (62.0%)."
DETAIL = (
    "Software expense includes $3,300.00 posted 2026-11-04 for Annual license, covering 2026-11-01 to 2027-10-31 "
    "(12 months)."
)
POLICY = (
    "A payment of $1,000.00 or more that covers more than one month is recorded as a prepaid expense and charged to "
    "expense evenly over the months it covers."
)

CASES = [
    # (case, draft, evidence, withheld)
    ("a verbatim quote with its citation", f"{ROSE} [1]", ROSE, False),
    ("evidence figures repeated", "Software expense was $8,100.00; $8,100.00 is the month [1][2].", ROSE, False),
    ("an unsigned figure is a magnitude", "Software expense rose $3,100.00 (62.0%) [1].", ROSE, False),
    ("the same value written differently", "Software expense rose $3,100 (62%) [1].", ROSE, False),
    ("a fall described as a fall", "Software expense fell $1,000.00 (10.0%) [1].", FELL, False),
    ("accounting parentheses are a minus", "A change of ($1,000.00) [1].", FELL, False),
    ("a typographic minus is a minus", "A change of \u2212$1,000.00 [1].", FELL, False),
    (
        "dates, a date range and a count",
        "Posted 2026-11-04, covering 2026-11-01 to 2027-10-31 (12 months) [2].",
        DETAIL,
        False,
    ),
    ("a policy figure repeated", "Payments of $1,000.00 or more are recorded as a prepaid expense.", POLICY, False),
    ("a direction word the evidence uses", "The license price increase [2].", f"{ROSE} {DETAIL} price increase", False),
    ("money sign flipped", "A change of -$3,100.00 [1].", ROSE, True),
    ("money sign flipped the other way", "A change of +$1,000.00 [1].", FELL, True),
    ("parentheses on a rise", "A change of ($3,100.00) [1].", ROSE, True),
    ("money read as a percentage", "Software expense changed 3,100.00% [1].", ROSE, True),
    ("a percentage read as money", "Software expense changed $62.0 [1].", ROSE, True),
    ("a bare number for money", "Software expense changed 3,100.00 [1].", ROSE, True),
    ("a signed percentage the evidence leaves unsigned", "Software expense changed +62.0% [1].", ROSE, True),
    ("direction flipped, money", "Software expense rose $1,000.00 [1].", FELL, True),
    ("direction flipped, percentage", "Software expense rose 10.0% [1].", FELL, True),
    ("direction flipped, no figure", "Software expense declined from the prior month [1].", ROSE, True),
    ("a new figure", "Software expense rose $9,999.00 [1].", ROSE, True),
    ("a date made of parts the evidence holds", "Posted 2027-11-04 [1].", DETAIL, True),
    # Compared as text, never rounded: past 28 significant digits a decimal context would round both sides to one value.
    ("thousands separators and trailing zeros", "Software expense was $8,100 [1].", ROSE, False),
    ("leading zeros are dropped: 007 is 7", "Due in 007 days [1].", "Due in 7 days.", False),
    ("zero written two ways", "A change of $0 [1].", "A change of $0.00.", False),
    (
        "a long integer that differs after the 28th digit",
        "Paid $123456789012345678901234567891 [1].",
        "Paid $123456789012345678901234567890.",
        True,
    ),
    (
        "a long fraction that differs after the 28th digit",
        "Paid $0.12345678901234567890123456789 [1].",
        "Paid $0.12345678901234567890123456788.",
        True,
    ),
    (
        "a long figure written differently",
        "Paid $123,456,789,012,345,678,901,234,567,890 [1].",
        "Paid $123456789012345678901234567890.00.",
        False,
    ),
    # Found by a live model run (2026-12-11): a true draft said the license "falls under this policy" and was withheld.
    (
        "a classification idiom is not a direction",
        "It rose $3,100.00 [1]; the license falls under the policy.",
        ROSE,
        False,
    ),
    ("the idiom does not hide a real fall", "It falls under the policy and fell $3,100.00 [1].", ROSE, True),
    # Stated limits: code does not catch these; the second-model verifier is the control, and it is a model.
    ("LIMIT: a number spelled out in words", "Software expense rose by nine thousand dollars [1].", ROSE, False),
    ("LIMIT: a true figure in the wrong role", "The prior month was $8,100.00 [1].", ROSE, False),
    ("LIMIT: a direction synonym outside the list", "Software expense climbed $1,000.00 [1].", FELL, False),
]


@pytest.mark.parametrize(("case", "draft", "evidence", "withheld"), CASES, ids=[c[0] for c in CASES])
def test_the_number_gate(case, draft, evidence, withheld):
    assert bool(number_gate(draft, f"{evidence} {POLICY}")) is withheld, number_gate(draft, f"{evidence} {POLICY}")


def _item(text: str, tail: str) -> tuple[str, Citation]:
    uri = f"ledger://acme-us/2026-11/{tail}"
    return text, Citation(document_id=uuid5(NAMESPACE_URL, uri), uri=uri, title=tail)


async def test_the_analyst_withholds_a_rise_written_for_a_fall_even_if_the_verifier_agrees():
    question = "Why did Software expense change, and what does the prepaid expense policy require?"
    analyst = Analyst(None, _LaxVerifier("Software expense rose $1,000.00 (10.0%) [1]."))
    assert await analyst._explain(question, [_item(FELL, "6100")]) == ("", [], False, "")
    told_true = Analyst(None, _LaxVerifier("Software expense fell $1,000.00 (10.0%) [1]."))
    assert (await told_true._explain(question, [_item(FELL, "6100")]))[2] is True


async def test_an_earlier_close_cannot_supply_this_months_direction():
    question = "Why did Software expense change, and what does the prepaid expense policy require?"
    earlier = _item(
        'In an earlier close (September) a controller accepted: "Software expense rose [earlier figure]."', "m"
    )
    analyst = Analyst(None, _LaxVerifier("Software expense rose $1,000.00 [1]."))
    assert (await analyst._explain(question, [_item(FELL, "6100")], [earlier]))[2] is False
