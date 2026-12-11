"""The prompt protocol the agents, the Bedrock adapter and the offline stub share.

Owns the Writer's abstention sentinel, `format_evidence` (the numbered "[n] text" lines a model is shown), the
pattern that reads those lines back, and `extract_json` (the first JSON object in a model reply). It deliberately
holds no model call and no heuristic: gateway/fake.py and gateway/bedrock.py use it, never the reverse.

The generate role receives "QUESTION: ...\n\nEVIDENCE:" followed by the numbered lines; the verify role receives
"ANSWER:\n...\n\nEVIDENCE:\n[1] ...".
"""

from __future__ import annotations

import json
import re

# The Writer's sentinel for "the evidence does not answer the question"; the graph maps it to
# reason no_relevant_evidence and shows that reason's sentence, never this string.
ABSTAIN_TEXT = "I can't answer that from the documents you have access to."

EVIDENCE_LINE = re.compile(r"^\[(\d+)\] (.*)$", re.MULTILINE)
_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


def extract_json(text: str) -> dict:
    """The first {...} block in a model reply, parsed."""
    m = _JSON_BLOCK.search(text)
    if not m:
        raise ValueError("model returned no JSON object")
    return json.loads(m.group(0))


def format_evidence(texts: list[str]) -> str:
    return "\n".join(f"[{i}] {' '.join(t.split())}" for i, t in enumerate(texts, start=1))
