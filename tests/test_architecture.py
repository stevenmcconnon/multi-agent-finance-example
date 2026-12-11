"""The harness rule as a test: vendor SDKs live in their doors, the agent never touches Postgres directly,
and every candidate query over chunks or facts carries the ACL predicate. Pure AST / string checks."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from finance_agents.retrieval import sql

PKG = Path(__file__).resolve().parents[1] / "services" / "finance_agents"
BOTO3_ALLOWED = {
    "gateway/bedrock.py",
    "retrieval/embed.py",
    "retrieval/rerank.py",
    "authz/verified_permissions.py",
    "events/sqs.py",  # the close event queue's one door to Simple Queue Service
}


def _imports(path: Path) -> set[str]:
    """Top-level module names imported anywhere in the file (including inside functions)."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def _files() -> list[Path]:
    return sorted(p for p in PKG.rglob("*.py") if "__pycache__" not in p.parts)


def test_boto3_only_behind_the_doors():
    # ingest/ may reach S3 directly (its raw-store door); every other AWS call has a named file.
    offenders = {str(p.relative_to(PKG)) for p in _files() if "boto3" in _imports(p)} - BOTO3_ALLOWED
    offenders = {o for o in offenders if not o.startswith("ingest/")}
    assert offenders == set(), f"boto3 imported outside its doors: {offenders}"


def test_agent_never_imports_psycopg():
    for p in (PKG / "agent").glob("*.py"):
        assert not ({"psycopg", "psycopg_pool"} & _imports(p)), f"{p.name} talks to Postgres directly"


def test_every_chunk_or_fact_query_carries_the_acl_predicate():
    queries = {
        name: val
        for name, val in vars(sql).items()
        if name.endswith("_SQL") and isinstance(val, str) and ("FROM chunks" in val or "FROM facts" in val)
    }
    assert {"DENSE_SQL", "SPARSE_SQL", "FACTS_SQL"} <= set(queries)
    for name, q in queries.items():
        assert sql.ACL_PREDICATE in q, f"{name} lacks the ACL predicate"
        assert q.index(sql.ACL_PREDICATE) < q.index("LIMIT"), f"{name} filters after LIMIT"


def test_documents_route_reuses_the_predicate():
    from finance_agents.api.routes import documents

    assert sql.ACL_PREDICATE in documents.DOCUMENTS_SQL and "d.deleted_at IS NULL" in documents.DOCUMENTS_SQL


@pytest.mark.parametrize(
    ("module", "classes"),
    [
        ("filing_assistant/agents/guard.py", {"Guard"}),
        ("filing_assistant/agents/researcher.py", {"Researcher"}),
        ("close/agents/reconciler.py", {"Reconciler"}),
        ("close/agents/preparer.py", {"Preparer"}),
        ("close/agents/reviewer.py", {"Reviewer"}),
        ("close/year_end.py", {"YearEnd"}),
    ],
)
def test_deterministic_agents_never_reference_the_gateway(module, classes):
    """The deterministic agents (filing_assistant/agents/{guard,researcher}.py; close/agents/{reconciler,preparer,
    reviewer}.py and close/year_end.py, one module per agent): no gateway import in the module, and no gateway
    attribute or name inside their bodies. The Analyst is the close's one model agent, so it is not listed."""
    tree = ast.parse((PKG / module).read_text())
    banned = {"gateway", "_gw", "get_gateway", "ModelGateway", "complete", "FakeGateway", "BedrockGateway"}
    if "/agents/" in module or module.startswith("close/"):  # one module per agent: the whole module may not import it
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import | ast.ImportFrom) for a in n.names}
        imported |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert {s for s in imported if s in banned or "gateway" in s.lower()} == set(), f"{module} imports the gateway"
    found = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name in classes]
    assert {c.name for c in found} == classes
    for cls in found:
        seen = set()
        for node in ast.walk(cls):
            if isinstance(node, ast.Name):
                seen.add(node.id)
            elif isinstance(node, ast.Attribute):
                seen.add(node.attr)
            elif isinstance(node, ast.Import | ast.ImportFrom):
                seen.update(a.name for a in node.names)
                seen.add(getattr(node, "module", None) or "")
        hits = {s for s in seen if s in banned or "gateway" in s.lower()}
        assert hits == set(), f"{cls.name} references the gateway: {hits}"
