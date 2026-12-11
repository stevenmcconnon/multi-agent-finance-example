"""Ingest command line: the pinned demo corpus, the `demo` summary and exit codes, the EDGAR User-Agent refusal."""

from __future__ import annotations

import pytest
from ingest_helpers import MSG


def _cli(monkeypatch, agent="demo-app someone@corp.test"):
    from finance_agents.ingest import cli, edgar

    async def ciks():
        return {}

    monkeypatch.setattr(edgar.settings, "edgar_user_agent", agent)
    monkeypatch.setattr(edgar, "ticker_to_cik", ciks)
    return cli


def test_demo_corpus_manifest_is_the_five_pinned_filings():
    from finance_agents.ingest import demo_corpus

    msgs = demo_corpus.messages(MSG["org_id"])
    assert [(m["ticker"], m["form"], m["source_id"]) for m in msgs] == [
        ("AAPL", "10-K", "0000320193-26-000026"),
        ("MSFT", "10-K", "0001193125-26-323660"),
        ("AAPL", "8-K", "0001140361-26-042798"),
        ("MSFT", "8-K", "0001193125-26-447173"),
        ("MSFT", "8-K", "0001193125-26-448357"),
    ]
    assert msgs[0]["uri"] == "https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm"
    assert all(m["filed_at"] and m["report_date"] and m["version"] == m["source_id"] for m in msgs)


def test_demo_command_reports_each_filing_and_fails_on_a_half_load(monkeypatch):
    from typer.testing import CliRunner

    cli = _cli(monkeypatch)

    async def ingest(msg):
        if msg["form"] == "10-K" and msg["ticker"] == "MSFT":
            raise RuntimeError("edgar 503")
        return "succeeded"

    async def ready(org, source_ids):  # what the database holds afterwards
        return {s: 7 for s in source_ids if s != "0001193125-26-323660"}

    monkeypatch.setattr(cli, "ingest_inline", ingest)
    monkeypatch.setattr(cli, "_ready", ready)
    result = CliRunner().invoke(cli.app, ["demo", "--inline"])
    assert result.exit_code == 1
    lines = result.output.strip().splitlines()
    assert lines[0] == "AAPL 10-K 0000320193-26-000026: ready (7 chunks)"
    assert lines[1] == "MSFT 10-K 0001193125-26-323660: FAILED edgar 503"
    assert lines[-1] == "demo corpus: 4/5 filings ready" and len(lines) == 6

    async def all_ready(org, source_ids):
        return {s: 7 for s in source_ids}

    monkeypatch.setattr(cli, "_ready", all_ready)
    result = CliRunner().invoke(cli.app, ["demo", "--inline"])
    assert result.exit_code == 0 and result.output.strip().endswith("demo corpus: 5/5 filings ready")


def test_placeholder_user_agent_is_refused_before_any_request(monkeypatch):
    from typer.testing import CliRunner

    cli = _cli(monkeypatch, agent="multi-agent-finance-example contact@example.com")
    for args in (["demo"], ["run", "--tickers", "AAPL"]):
        result = CliRunner().invoke(cli.app, args)
        assert result.exit_code == 2 and "Traceback" not in result.output
        assert "set EDGAR_USER_AGENT in .env" in result.output and len(result.output.strip().splitlines()) == 1


async def test_edgar_403_becomes_the_user_agent_message(monkeypatch):
    from functools import partial

    import httpx
    from finance_agents.ingest import edgar

    transport = httpx.MockTransport(lambda request: httpx.Response(403))
    monkeypatch.setattr(edgar.httpx, "AsyncClient", partial(httpx.AsyncClient, transport=transport))
    with pytest.raises(edgar.EdgarAccessError, match="EDGAR_USER_AGENT"):
        await edgar.fetch_document("https://www.sec.gov/x")
