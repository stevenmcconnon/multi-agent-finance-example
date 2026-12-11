"""Ingest filing records: EDGAR discovery per ticker and form, the facts filter and the access groups by form."""

from __future__ import annotations

from finance_agents.ingest import facts
from finance_agents.ingest.acl import groups_for
from ingest_helpers import MSG

COMPANYFACTS = {
    "facts": {
        "us-gaap": {
            "Revenues": {
                "units": {
                    "USD": [
                        {
                            "start": "2023-10-01",
                            "end": "2024-09-28",
                            "val": 391035000000,
                            "accn": MSG["source_id"],
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-11-01",
                            "frame": "CY2024",
                        },
                        {
                            "start": "2022-09-25",
                            "end": "2023-09-30",
                            "val": 383285000000,
                            "accn": "0000320193-23-000106",
                            "fy": 2023,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2023-11-03",
                        },
                    ]
                }
            },
            "EarningsPerShareDiluted": {
                "units": {
                    "USD/shares": [
                        {
                            "start": "2023-10-01",
                            "end": "2024-09-28",
                            "val": 6.08,
                            "accn": MSG["source_id"],
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-11-01",
                        }
                    ]
                }
            },
            "Assets": {
                "units": {
                    "USD": [
                        {
                            "end": "2024-09-28",
                            "val": 364980000000,
                            "accn": MSG["source_id"],
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2024-11-01",
                        }
                    ]
                }
            },
            "SomethingElse": {"units": {"USD": [{"end": "2024-09-28", "val": 1, "accn": MSG["source_id"]}]}},
        }
    }
}


def test_facts_keep_only_this_filing_and_parse_units_periods():
    rows = facts.extract(COMPANYFACTS, MSG["source_id"], "AAPL")
    by = {r["concept"]: r for r in rows}
    assert set(by) == {"Revenues", "EarningsPerShareDiluted", "Assets"}
    assert by["Revenues"]["value"] == 391035000000 and by["Revenues"]["unit"] == "USD"
    assert (by["Revenues"]["period_start"], by["Revenues"]["period_end"]) == ("2023-10-01", "2024-09-28")
    assert by["Revenues"]["provenance"]["frame"] == "CY2024" and by["Revenues"]["provenance"]["fy"] == 2024
    assert by["EarningsPerShareDiluted"]["unit"] == "USD/shares"
    assert by["Assets"]["period_start"] is None and '"val": 364980000000' in by["Assets"]["provenance"]["raw_text"]
    assert all(r["entity"] == "AAPL" and r["provenance"]["accn"] == MSG["source_id"] for r in rows)


async def test_discover_skips_an_unknown_ticker(monkeypatch):
    from finance_agents.ingest import edgar, workflow

    async def ciks():
        return {"AAPL": 320193}

    async def submissions(cik):
        return [
            {
                "form": "10-K",
                "accessionNumber": "0000320193-24-000123",
                "primaryDocument": "aapl.htm",
                "filingDate": "2024-11-01",
                "reportDate": "2024-09-28",
            }
        ]

    monkeypatch.setattr(edgar, "ticker_to_cik", ciks)
    monkeypatch.setattr(edgar, "submissions", submissions)
    msgs = await workflow.discover(MSG["org_id"], ["NOPE", "aapl"], ["10-K"], 2)
    assert [m["ticker"] for m in msgs] == ["AAPL"] and msgs[0]["cik"] == 320193


async def test_discover_takes_the_newest_per_form(monkeypatch):
    from finance_agents.ingest import edgar, workflow

    async def ciks():
        return {"MSFT": 789019}

    async def submissions(cik):
        rows = [("8-K", "a3"), ("8-K", "a2"), ("4", "x"), ("10-K", "k2"), ("8-K", "a1"), ("10-K", "k1")]
        return [
            {"form": f, "accessionNumber": a, "primaryDocument": "d.htm", "filingDate": "2026-01-01", "reportDate": ""}
            for f, a in rows
        ]

    monkeypatch.setattr(edgar, "ticker_to_cik", ciks)
    monkeypatch.setattr(edgar, "submissions", submissions)
    msgs = await workflow.discover(MSG["org_id"], ["MSFT"], ["10-K", "8-K"], 1)
    assert [(m["form"], m["source_id"]) for m in msgs] == [("10-K", "k2"), ("8-K", "a3")]


def test_acl_groups_follow_contracts():
    assert groups_for("8-K") == ("engineering", "finance", "analysts")
    assert groups_for("10-K/A") == groups_for("10-K") == ("finance", "analysts")
