"""LangSmith is an opt-in second sink. These tests read configuration only (the environment the SDK reads); no run is
executed and nothing is sent."""

from __future__ import annotations

import os

import pytest
from finance_agents.close import CLOSE_AGENT_VERSION, service
from finance_agents.config import settings
from finance_agents.observability.langsmith_tracing import langsmith_config, setup_langsmith
from langsmith import utils as ls_utils

VARS = ("TRACING", "API_KEY", "PROJECT", "HIDE_INPUTS", "HIDE_OUTPUTS", "TRACING_V2")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for v in VARS:  # set-then-overwrite so monkeypatch restores the real environment afterwards
        monkeypatch.setenv(f"LANGSMITH_{v}", "")
        monkeypatch.setenv(f"LANGCHAIN_{v}", "")
    ls_utils.get_env_var.cache_clear()
    yield
    ls_utils.get_env_var.cache_clear()


def configure(monkeypatch, tracing: bool, key: str) -> None:
    monkeypatch.setattr(settings, "langsmith_tracing", tracing)
    monkeypatch.setattr(settings, "langsmith_api_key", key)
    monkeypatch.setattr(settings, "langsmith_project", "demo-project")


def test_defaults_enable_nothing():
    assert (settings.langsmith_tracing, settings.langsmith_api_key) == (False, "")
    assert setup_langsmith(private=True) is False
    assert not os.environ["LANGSMITH_TRACING"] and not os.environ["LANGSMITH_API_KEY"]
    assert ls_utils.tracing_is_enabled() is False


@pytest.mark.parametrize(("tracing", "key"), [(True, ""), (False, "lsv2_test_key")])
def test_the_flag_alone_or_a_key_alone_sends_nothing(monkeypatch, tracing, key):
    configure(monkeypatch, tracing, key)
    assert setup_langsmith(private=True) is False
    assert ls_utils.tracing_is_enabled() is False and not os.environ["LANGSMITH_API_KEY"]


def test_the_close_turns_tracing_on_with_inputs_and_outputs_hidden(monkeypatch):
    configure(monkeypatch, True, "lsv2_test_key")
    assert setup_langsmith(private=True) is True
    ls_utils.get_env_var.cache_clear()
    assert ls_utils.tracing_is_enabled() is True
    assert ls_utils.get_env_var("PROJECT") == "demo-project"
    # the client reads exactly these two to decide hide_inputs / hide_outputs (langsmith/client.py)
    assert ls_utils.get_env_var("HIDE_INPUTS") == "true" and ls_utils.get_env_var("HIDE_OUTPUTS") == "true"


def test_the_chat_path_does_not_hide_content(monkeypatch):
    configure(monkeypatch, True, "lsv2_test_key")
    assert setup_langsmith() is True
    assert not os.environ["LANGSMITH_HIDE_INPUTS"] and not os.environ["LANGSMITH_HIDE_OUTPUTS"]


def test_run_config_matches_a_run_by_thread_and_trace_without_naming_a_person():
    cfg = langsmith_config("close", "t-1", "abc123")
    assert cfg["tags"] == ["use_case:close"]
    assert cfg["metadata"] == {
        "use_case": "close",
        "thread_id": "t-1",
        "agent_version": CLOSE_AGENT_VERSION,
        "otel_trace_id": "abc123",
    }
    assert "agent_version" not in langsmith_config("chat", "t-2")["metadata"]


def test_the_close_graph_config_carries_the_langsmith_tags_and_no_person():
    from pathlib import Path

    from finance_agents.close import graph

    config = service._config("t-1", "a" * 32)
    assert config["configurable"] == {"thread_id": "close:t-1"}  # the checkpoint key; the plain id is in metadata
    assert config["tags"] == ["use_case:close"]
    assert config["metadata"] == {
        "use_case": "close",
        "thread_id": "t-1",
        "agent_version": CLOSE_AGENT_VERSION,
        "otel_trace_id": "a" * 32,
    }
    assert "organization" not in str(config) and "user" not in str(config["metadata"])  # those stay in the audit table
    assert "otel_trace_id" not in service._config("t-1")["metadata"]  # tracing off: no trace id to name
    src = Path(graph.__file__).parents[1]
    entry_points = [p for p in src.rglob("*.py") if "setup_tracing(private=True)" in p.read_text()]
    assert {p.name for p in entry_points} >= {"app.py", "http.py", "cli.py", "workflow.py"}
    for p in entry_points:  # whoever starts private OpenTelemetry tracing for the close starts private LangSmith too
        assert "setup_langsmith(private=True)" in p.read_text(), p
