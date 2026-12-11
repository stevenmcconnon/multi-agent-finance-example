"""What every tool in the close shares: the books source, the result helpers, the spec builder, the read-tool base.
Nothing else.

Owns `BooksSource` (the default, `demo_source`, lives in demo_data.py and is re-exported here), `ok` / `refused` (a
business refusal is a result with a stable `error` code, never an exception, so the runner does not retry it), `spec`
(builds a `ToolSpec` whose schemas come from the pydantic models in `tool_contracts.py`) and `ReadTool`. It
deliberately holds no individual tool and no ledger logic (`tools.py`).
"""

from __future__ import annotations

from collections.abc import Callable

from pydantic import BaseModel

from ..contracts import Principal, RiskLevel, ToolCall, ToolResult, ToolSpec
from .books import Books
from .demo_data import demo_source as demo_source
from .tool_contracts import PeriodInput

BooksSource = Callable[[Principal, str, str], Books]


def ok(tool: str, out: BaseModel) -> ToolResult:
    return ToolResult(tool=tool, ok=True, output=out.model_dump(mode="json"))


def refused(tool: str, error: str) -> ToolResult:
    return ToolResult(tool=tool, ok=False, error=error)


class ReadTool:
    """Shared by the three tools that read the books and compute: subclasses say what they compute."""

    spec: ToolSpec

    def __init__(self, source: BooksSource) -> None:
        self._source = source

    async def run(self, principal: Principal, call: ToolCall) -> ToolResult:
        inp = PeriodInput(**call.arguments)
        try:
            books = self._source(principal, inp.entity, inp.period)
        except KeyError:
            return refused(self.spec.name, "books_not_found")
        return ok(self.spec.name, await self._result(books))

    async def _result(self, books: Books) -> BaseModel:
        raise NotImplementedError


def spec(
    name: str,
    text: str,
    inp: type[BaseModel],
    out: type[BaseModel],
    risk: RiskLevel,
    roles: list[str],
    stores: bool = False,
) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=text,
        input_schema=inp.model_json_schema(),
        output_schema=out.model_json_schema(),
        risk=risk,
        required_roles=roles,
        stores=stores,
    )
